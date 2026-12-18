"""Build blinded cases: a mainline fix, its hidden Fixes: target, and the pool of earlier commits.

Usage: python build_cases.py --since 2026-06-01 --window-start 2024-08-01 fs/smb net/mptcp io_uring

A case qualifies when the fix carries a Fixes: tag whose target
  * resolves in the clone,
  * is an ancestor of the fix,
  * touches the subsystem path, and
  * was committed after the window start.
The pool is every non-merge commit that touches the subsystem path between the
window start and the fix's parent. The answer key never enters any prompt.
"""

import argparse
import hashlib
import json
import re
from pathlib import Path

from pz import gitx

ROOT = Path(__file__).parent
DATA = ROOT / "data"


def candidates(path, since, until):
    out = gitx.git("log", "--no-merges", f"--since={since}", f"--until={until}", "--format=%H", "--grep=^Fixes:", "-i", "--", path)
    return [h for h in out.splitlines() if h]


def pool_for(fix, path, window_start):
    out = gitx.git("rev-list", "--no-merges", "--reverse", f"--since={window_start}", f"{fix}^", "--", path)
    return [h for h in out.splitlines() if h]


def kind(fix, fix_files):
    """add-only when the fix deletes no line in any file (git blame then has nothing to point at)."""
    numstat = gitx.git("show", "--format=", "--numstat", fix)
    deleted = 0
    for line in numstat.splitlines():
        parts = line.split("\t")
        if len(parts) == 3 and parts[1].isdigit():
            deleted += int(parts[1])
    return "add-only" if deleted == 0 else "modify"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--since", default="2026-06-01")
    ap.add_argument("--window-start", default="2024-08-01")
    ap.add_argument("--max-commit-chars", type=int, default=24000)
    ap.add_argument("--until", default="2026-12-18")
    ap.add_argument("--per-path", type=int, default=12, help="random sample size per subsystem (seeded)")
    ap.add_argument("--seed", type=int, default=20261218)
    ap.add_argument("--out", default="cases.json")
    args = ap.parse_args()
    DATA.mkdir(exist_ok=True)
    cases, skipped = [], {}

    def skip(reason):
        skipped[reason] = skipped.get(reason, 0) + 1

    import random

    eligible = {}
    for path in args.paths:
        eligible[path] = 0
        found = []
        for fix in candidates(path, args.since, args.until):
            raw = gitx.message(fix)
            if gitx.meta(fix)["subject"].lower().startswith("revert"):
                skip("revert")
                continue
            targets = []
            for prefix in gitx.FIXES.findall(raw):
                full = gitx.resolve(prefix)
                if full:
                    targets.append(full)
            if not targets:
                skip("fixes target not in clone")
                continue
            ws = args.window_start
            near = [t for t in targets if gitx.meta(t)["date"][:10] >= ws and any(f.startswith(path.rstrip("/") + "/") for f in gitx.files(t))]
            if not near:
                skip("fixes target outside subsystem window")
                continue
            found.append((fix, raw, targets))
        eligible[path] = len(found)
        rng = random.Random(f"{args.seed}:{path}")
        picked = rng.sample(found, min(args.per_path * 2, len(found)))
        kept = 0
        for fix, raw, targets in picked:
            if kept >= args.per_path:
                break
            pool = pool_for(fix, path, args.window_start)
            pool_set = set(pool)
            truth = [t for t in targets if t in pool_set]
            if not truth:
                skip("fixes target not an ancestor in window")
                continue
            fix_files = gitx.files(fix)
            fm = gitx.meta(fix)
            body = gitx.FIXES.sub("", raw)
            named = any(t[:8] in body for t in truth)
            cid = "PZ-" + hashlib.sha1(fix.encode()).hexdigest()[:6].upper()
            kept += 1
            cases.append(
                dict(
                    id=cid,
                    path=path,
                    fix=fix,
                    fix_date=fm["date"],
                    fix_subject=fm["subject"],
                    fix_files=fix_files,
                    fix_kind=kind(fix, fix_files),
                    named_in_text=named,
                    truth=truth,
                    all_fixes_targets=targets,
                    pool=pool,
                    truth_age_days=None,
                    window_start=args.window_start,
                )
            )
    for c in cases:
        tdate = gitx.meta(c["truth"][0])["date"]
        from datetime import datetime

        c["truth_date"] = tdate
        c["truth_age_days"] = (datetime.fromisoformat(c["fix_date"]) - datetime.fromisoformat(tdate)).days
        c["truth_index"] = [c["pool"].index(t) for t in c["truth"]]
    out = DATA / args.out
    out.write_text(json.dumps(dict(args=vars(args), skipped=skipped, eligible=eligible, cases=cases), indent=1))
    print(len(cases), "cases;", "eligible", eligible, "skipped", skipped)
    for c in cases:
        print(c["id"], c["path"], c["fix_kind"], len(c["pool"]), "age", c["truth_age_days"], c["fix_subject"][:70])


if __name__ == "__main__":
    main()
