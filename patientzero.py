"""Patient Zero CLI: which kernel commit broke it?

From a regression report (no fix yet), reading every commit between two tags:

    python patientzero.py report report.txt --good v7.3 --bad v7.4-rc1

From a fix, reading every earlier commit to the subsystem:

    python patientzero.py fix <fix-sha> --path fs/smb/server [--since 2024-08-01]

Each mode is one Savant request. Ids in the answer are checked against the list that was sent, and quotes against
the real commit. In fix mode, a Fixes: tag on the fix is hidden from the model and shown afterwards for comparison.
"""

import argparse
import json
import os
import sys
from pathlib import Path


def report_mode(args):
    from pz import pack, savant
    from score import parse
    from score_reports import quote_check
    import regz.build_release as br

    text = Path(args.report).read_text("utf8", errors="replace")
    lines = text.strip().splitlines()
    subject, body = (lines[0], "\n".join(lines[1:])) if lines else ("", "")
    recs = br.records(args.good, args.bad)
    case = dict(id="RB-LIVE", kind="range", good=args.good, bad=args.bad, pool=[r["sha"] for r in recs],
                report_subject=subject, report=body.strip(), report_date="", dir_hint="")
    body_req, info = pack.build(case, "whole")
    print(f"Reading all {len(recs):,} commits in {args.good}..{args.bad} (~{info['est_tokens']:,} tokens) ...", file=sys.stderr)
    content, meta = savant.call(body_req, info["est_tokens"], effort=args.effort)
    ans = parse(content)
    if not ans:
        sys.exit(f"No usable answer: {meta.get('error') or (content or '')[:300]}")
    idmap, blk = pack.blocks(case)
    rev = {v: k for k, v in idmap.items()}
    by_sha = {r["sha"]: r for r in recs}
    out = dict(range=f"{args.good}..{args.bad}", commits=len(recs), bug=ans.get("bug_summary"), abstain=ans.get("abstain"),
               prompt_tokens=meta.get("prompt_tokens"), seconds=meta.get("seconds"), candidates=[])
    for c in ans.get("candidates", []):
        sha = rev.get(c["id"])
        if sha:
            r = by_sha[sha]
            out["candidates"].append(dict(sha=sha, subject=r["subject"], date=r["date"], files=r["files"], reason=c["reason"],
                                          confidence=c.get("confidence"), quote_verified=quote_check(case, c["quote"], blk[sha])))
    if args.json:
        print(json.dumps(out, indent=1))
        return
    print(f"\nRegression: {out['bug']}\n")
    if not out["candidates"]:
        print("No commit in this range plausibly caused it. Check the good and bad tags.")
    for i, c in enumerate(out["candidates"], 1):
        print(f"{i}. {c['sha'][:12]} ({c['date']}) {c['subject']}")
        print(f"   files: {', '.join(c['files'][:5])}{' ...' if len(c['files']) > 5 else ''}")
        print(f"   why: {c['reason']}\n")
    if out["candidates"]:
        print(f"To confirm the first pick: git revert {out['candidates'][0]['sha'][:12]} on {args.bad}, or bisect between its parent and itself.")
    print(f"{out['prompt_tokens']:,} input tokens, {out['seconds']} s", file=sys.stderr)


def fix_mode(args):
    from pz import gitx, pack, savant, versions
    from score import parse, quote_ok

    fix = gitx.resolve(args.fix)
    if not fix:
        sys.exit(f"{args.fix}: not found in {gitx.REPO}")
    pool = [h for h in gitx.git("rev-list", "--no-merges", "--reverse", f"--since={args.since}", f"{fix}^", "--", args.path).splitlines() if h]
    case = dict(id="PZ-LIVE-" + fix[:8], path=args.path, fix=fix, fix_files=gitx.files(fix), pool=pool, window_start=args.since)
    body, info = pack.build(case, "whole")
    print(f"Reading {len(pool)} commits to {args.path} since {args.since} (~{info['est_tokens']:,} tokens) ...", file=sys.stderr)
    content, meta = savant.call(body, info["est_tokens"], effort=args.effort)
    ans = parse(content)
    if not ans:
        sys.exit(f"No usable answer: {meta.get('error') or (content or '')[:300]}")
    idmap, blk = pack.blocks(case)
    rev = {v: k for k, v in idmap.items()}
    tagged = gitx.FIXES.findall(gitx.message(fix))
    hidden = [h for h in (gitx.resolve(p) for p in tagged) if h]
    out = dict(fix=fix, bug=ans.get("bug_summary"), abstain=ans.get("abstain"), prompt_tokens=meta.get("prompt_tokens"),
               seconds=meta.get("seconds"), candidates=[], fixes_tag=hidden)
    for c in ans.get("candidates", []):
        sha = rev.get(c["id"])
        if not sha:
            continue
        m = gitx.meta(sha)
        out["candidates"].append(dict(
            id=c["id"], sha=sha, subject=m["subject"], date=m["date"][:10],
            quote=c["quote"], quote_verified=quote_ok(c["quote"], blk[sha]), reason=c["reason"], confidence=c.get("confidence"),
            affected=versions.affected(sha, fix), matches_fixes_tag=sha in hidden,
        ))
    if args.json:
        print(json.dumps(out, indent=1))
        return
    print(f"\nBug: {out['bug']}\n")
    if not out["candidates"]:
        print(f"No commit since {args.since} plausibly introduced this bug: its origin is probably older. Re-run with an earlier --since.")
        if tagged and not hidden:
            print(f"(The developer's Fixes: tag points at {', '.join(tagged)}, which is outside the history read.)")
    for i, c in enumerate(out["candidates"], 1):
        tick = "verified" if c["quote_verified"] else "NOT FOUND in diff"
        print(f"{i}. {c['sha'][:12]} ({c['date']}) {c['subject']}")
        print(f"   evidence ({tick}):")
        for line in c["quote"].splitlines():
            print("     " + line)
        print(f"   why: {c['reason']}")
        a = c["affected"]
        print(f"   affected releases: {a['first'] or 'unreleased'} up to {a['fixed_in'] or 'not yet released'}")
        if hidden:
            print(f"   matches the developer's Fixes: tag: {'yes' if c['matches_fixes_tag'] else 'no'}")
        print()
    print(f"{out['prompt_tokens']:,} input tokens, {out['seconds']} s", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", default=os.environ.get("PZ_REPO", "D:/kernel/linux"))
    ap.add_argument("--effort", default="high")
    ap.add_argument("--json", action="store_true")
    sub = ap.add_subparsers(dest="mode", required=True)
    r = sub.add_parser("report", help="regression report in, culprit out")
    r.add_argument("report", help="text file: first line is the subject, the rest is the report body")
    r.add_argument("--good", required=True, help="last good tag, e.g. v7.3")
    r.add_argument("--bad", required=True, help="first bad tag, e.g. v7.4-rc1")
    f = sub.add_parser("fix", help="fix in, introducing commit out")
    f.add_argument("fix")
    f.add_argument("--path", required=True, help="subsystem directory, e.g. fs/smb/server")
    f.add_argument("--since", default="2024-08-01", help="oldest commit to read")
    args = ap.parse_args()
    os.environ["PZ_REPO"] = args.repo
    from pz import gitx

    gitx.REPO = args.repo
    (report_mode if args.mode == "report" else fix_mode)(args)


if __name__ == "__main__":
    main()
