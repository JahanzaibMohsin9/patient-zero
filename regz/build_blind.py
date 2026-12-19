"""Blind benchmark: report -> culprit, where the search scope comes from the report, never from the culprit.

python regz/build_blind.py select --n 30     # choose and freeze the cases (data/blind/cases_frozen.json)
python regz/build_blind.py pools            # build each case's candidate pool under the token cap (needs blobs)

Selection, decided before any model run and applied in a fixed order (newest culprit first, the same order
build_regz.py used), over regzbot regressions that are NOT among the 70 cases of the primary benchmark:
  * the same report rules as the primary benchmark: the first linked message is a report, not a patch; it has a
    date; after cleaning it is at least 200 characters; it does not contain the culprit's subject; the culprit was
    committed before the report and is not a merge;
  * non-security: the title and report do not mention CVE, security, exploit, vulnerability or privilege;
  * the first message is not an [RFC] posting either, and the report does not contain 75% or more of the
    culprit subject's words (a fuzzier version of the subject check, which catches near-verbatim quotes);
  * the report can be scoped blind by rule A or rule B below; otherwise it is skipped.

Scope, from the report only:
  * rule A, the subject prefix: the first "name:" token of the cleaned subject ("r8169", "io_uring/futex",
    "platform/x86"); the reference commits are those from the 365 days before the report whose subject starts with it;
  * rule B, the mailing list (only if rule A gives nothing): the lore list the report was sent to, if it is a
    subsystem list (not lkml, stable, regressions or all); the reference commits are those from the 365 days before
    the report that touch a path listed (F:) under a MAINTAINERS entry for that list (L:). MAINTAINERS is read at
    the clone's HEAD; it records who maintains what, not which commit broke anything;
  * at least 5 reference commits are required. The scope is the deepest directory that 80% of the reference commits
    touch (commits that only touch Documentation/, include/ or MAINTAINERS are not counted); if no directory below the
    top level reaches 80%, the top-level directory they touch most;
  * the pool is every non-merge commit touching the scope, newest first back from the report date, added until
    the history reaches the token cap (2.5M tokens, the largest size that has answered reliably), then shown oldest
    first. Diffs are limited to the scope.
The culprit is NOT used for any of this. Whether it falls inside the pool is an outcome we report ("coverage").
"""

import argparse
import collections
import email
import email.policy
import email.utils
import hashlib
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_regz import body_text, clean_report, fetch, leaks  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
BL = DATA / "blind"
SECURITY = re.compile(r"\bCVE-\d|\bsecurity\b|\bexploit|\bvulnerab|privilege escalation", re.I)
TAG = re.compile(r"^\s*((\[[^\]]*\]|re:|fwd?:|aw:)\s*)+", re.I)
PREFIX = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_./+-]{1,40}):\s")
GENERIC = {"regression", "bug", "issue", "problem", "linux", "kernel", "question", "help", "report", "warning", "oops", "panic", "crash"}
TOKEN_CAP = 2_500_000
GENERIC_LISTS = {"lkml", "linux-kernel", "stable", "regressions", "all", "linux-next"}
IGNORE = ("Documentation/", "include/", "MAINTAINERS")


def load_log():
    """commit -> (date, subject, files) for every non-merge commit since 2024-07-01 (data/blind/alllog.txt)."""
    out = []
    for rec in (BL / "alllog.txt").read_text("utf8", errors="replace").split("\x00")[1:]:
        lines = rec.strip("\n").split("\n")
        sha, date, subj = (lines[0].split("\t", 2) + ["", ""])[:3]
        out.append((sha, datetime.fromisoformat(date), subj, [f for f in lines[1:] if f.strip()]))
    return out


def dir2(f):
    parts = f.split("/")
    return "/".join(parts[:2]) if len(parts) > 2 else parts[0]


def prefix_of(subject):
    s = TAG.sub("", subject).strip()
    m = PREFIX.match(s)
    if not m:
        return None
    p = m.group(1)
    if p.lower() in GENERIC or re.fullmatch(r"v?\d+(\.\d+)*(-rc\d+)?", p):
        return None
    return p


_MAINT = {}


def maint_matcher(lst):
    """A test for "this file is under an F: path of a MAINTAINERS entry that lists lst@ under L:"."""
    import fnmatch
    if lst in _MAINT:
        return _MAINT[lst]
    pats, ent = [], []
    for line in (BL / "MAINTAINERS").read_text("utf8", errors="replace").splitlines() + [""]:
        if not line.strip():
            if any(l.startswith("L:") and (lst + "@") in l for l in ent):
                pats += [l[2:].strip() for l in ent if l.startswith("F:")]
            ent = []
        else:
            ent.append(line)
    exact = {p.rstrip("/") for p in pats if "*" not in p and "?" not in p}
    globs = [p for p in pats if "*" in p or "?" in p]

    def match(f):
        parts = f.split("/")
        if any("/".join(parts[:i]) in exact for i in range(1, len(parts) + 1)):
            return True
        return any(fnmatch.fnmatch(f, g) for g in globs)

    _MAINT[lst] = match if pats else None
    return _MAINT[lst]


def scope_for(prefix, lst, rdate, log):
    lo = rdate - timedelta(days=365)
    ref, rule = [], None
    if prefix:
        pl = prefix.lower() + ":"
        ref = [files for sha, d, subj, files in log if lo <= d < rdate and subj.lower().startswith(pl)]
        rule = "A"
    if len(ref) < 5 and lst and lst not in GENERIC_LISTS:
        match = maint_matcher(lst)
        if match:
            ref = [files for sha, d, subj, files in log if lo <= d < rdate and any(match(f) for f in files)]
            rule = "B"
    ref = [[f for f in fs if not f.startswith(IGNORE)] for fs in ref]
    ref = [fs for fs in ref if fs]
    if len(ref) < 5:
        return None, rule, len(ref), {}
    cnt = collections.Counter()
    for fs in ref:
        dirs = set()
        for f in fs:
            parts = f.split("/")[:-1]
            dirs.update("/".join(parts[:i]) for i in range(1, len(parts) + 1))
        cnt.update(dirs)
    n = len(ref)
    deep = [d for d, k in cnt.items() if k >= 0.8 * n]
    if deep:
        scope = max(deep, key=lambda d: (d.count("/"), cnt[d]))
    else:
        tops = [d for d in cnt if "/" not in d]
        if not tops:
            return None, rule, n, {}
        scope = max(tops, key=lambda d: cnt[d])
    return scope, rule, n, {d: round(cnt[d] / n, 2) for d in sorted(cnt, key=lambda d: -cnt[d])[:6]}


def fuzzy_leak(text, culprit_subject):
    tail = culprit_subject.lower().split(": ")[-1]
    words = [w for w in re.findall(r"[a-z0-9_]{3,}", tail)]
    if len(words) < 4:
        return False
    have = set(re.findall(r"[a-z0-9_]{3,}", text.lower()))
    return sum(w in have for w in words) / len(words) >= 0.75


def select(n_target):
    rows = json.loads((DATA / "regz_ok.json").read_text("utf8"))
    rows.sort(key=lambda r: r["culprit_date"], reverse=True)
    used = {c["report_url"] for c in json.loads((DATA / "regz_cases.json").read_text("utf8"))["cases"]}
    log = load_log()
    cases, skipped = [], collections.Counter()
    for r in rows:
        if len(cases) >= n_target:
            break
        if r["report"] in used:
            continue
        raw = fetch(r["report"])
        if not raw:
            skipped["report not fetched"] += 1
            continue
        msg = email.message_from_bytes(raw, policy=email.policy.default)
        subject = str(msg.get("Subject", ""))
        if "PATCH" in subject.upper() or "[RFC" in subject.upper():
            skipped["first message is a patch"] += 1
            continue
        try:
            rdate = email.utils.parsedate_to_datetime(msg.get("Date")).astimezone(timezone.utc)
        except Exception:
            skipped["no date"] += 1
            continue
        try:
            text = body_text(msg) or ""
        except Exception:
            text = ""
        subj, report = clean_report(subject, text)
        if len(report) < 200:
            skipped["report too short"] += 1
            continue
        if leaks(subj + "\n" + report, r["culprit_subject"]) or fuzzy_leak(subj + "\n" + report, r["culprit_subject"]):
            skipped["report names the culprit"] += 1
            continue
        if datetime.fromisoformat(r["culprit_date"]) >= rdate:
            skipped["culprit committed after report"] += 1
            continue
        if not r["culprit_files"]:
            skipped["culprit is a merge or empty"] += 1
            continue
        if SECURITY.search(r["title"] + "\n" + subj + "\n" + report):
            skipped["security-related"] += 1
            continue
        prefix = prefix_of(subj)
        m = re.match(r"https://lore.kernel.org/([^/]+)/", r["report"])
        lst = m.group(1) if m else None
        scope, rule, nmatch, top = scope_for(prefix, lst, rdate, log)
        if not scope:
            skipped["cannot be scoped from the subject prefix or mailing list"] += 1
            continue
        cid = "BL-" + hashlib.sha1(r["report"].encode()).hexdigest()[:6].upper()
        cases.append(dict(id=cid, kind="report", path=scope, scope_rule=dict(rule=rule, prefix=prefix, mailing_list=lst, reference_commits=nmatch, dir_share=top),
                          report_url=r["report"], report_subject=subj, report=report, report_date=rdate.isoformat(),
                          title=subj, truth=[r["culprit_full"]], truth_subject=r["culprit_subject"], truth_date=r["culprit_date"],
                          fix=None, fix_files=[], regzbot_fixes=r.get("fixes") or [], bisect_mentioned=bool(re.search(r"\bbisect", text, re.I))))
    frozen = dict(created=datetime.now(timezone.utc).isoformat(), rules=__doc__, skipped=dict(skipped), cases=cases)
    blob = json.dumps(frozen, indent=1)
    (BL / "cases_frozen.json").write_text(blob, "utf8")
    (BL / "cases_frozen.sha256").write_text(hashlib.sha256(blob.encode()).hexdigest() + "\n")
    print(len(cases), "cases;", dict(skipped))
    for c in cases:
        print(c["id"], c["scope_rule"]["rule"], c["path"], c["scope_rule"]["prefix"] or c["scope_rule"]["mailing_list"], "|", c["report_subject"][:60], "|", c["truth_subject"][:50])


def prefetch(shas, path):
    """Fetch, in one request, the blobs these commits change under path (the clone is blobless)."""
    import subprocess
    from pz import gitx
    ids = set()
    for h in shas:
        for line in gitx.git("diff-tree", "-r", "--no-renames", "--no-commit-id", h, "--", path, lazy=False).splitlines():
            parts = line.split()
            if len(parts) >= 4 and line.startswith(":"):
                ids.update(x for x in parts[2:4] if set(x) != {"0"})
    if not ids:
        return 0
    out = gitx.git("cat-file", "--batch-check", input=("\n".join(ids) + "\n").encode(), lazy=False)
    missing = [l.split()[0] for l in out.splitlines() if l.endswith("missing")]
    if missing:
        subprocess.run(["git", "-C", gitx.REPO, "-c", "fetch.negotiationAlgorithm=noop", "fetch", "origin", "--no-tags", "--no-write-fetch-head",
                        "--recurse-submodules=no", "--filter=blob:none", "--stdin"], input=("\n".join(missing) + "\n").encode(), capture_output=True)
    return len(missing)


def pools(shard=0, of=1):
    """Build pools for every frozen case (or the shard-th of `of` shards); one file per case in data/blind/pools/."""
    from pz import gitx, pack
    fr = json.loads((BL / "cases_frozen.json").read_text("utf8"))
    (BL / "pools").mkdir(exist_ok=True)
    for k, c in enumerate(fr["cases"]):
        if k % of != shard or (BL / "pools" / f"{c['id']}.json").exists():
            continue
        rdate = datetime.fromisoformat(c["report_date"]).strftime("%Y-%m-%dT%H:%M:%SZ")
        shas = [h for h in gitx.git("rev-list", "--no-merges", "--since=2024-08-01", f"--until={rdate}", "HEAD", "--", c["path"]).splitlines() if h]
        chosen, used, i, fetched = [], 0, 0, 0
        while i < len(shas) and used <= TOKEN_CAP:
            batch = shas[i:i + 250]
            fetched += prefetch(batch, c["path"])
            for s in batch:
                t = pack.ntok(pack.commit_block(s, "C00000", [c["path"]]))
                if used + t > TOKEN_CAP:
                    used = TOKEN_CAP + 1
                    break
                chosen.append(s)
                used += t
            i += 250
        pool = list(reversed(chosen))
        start = gitx.meta(pool[0])["date"][:10] if pool else None
        rec = dict(c, pool=pool, window_start=start, pool_tokens_est=min(used, TOKEN_CAP), scope_commits_total=len(shas),
                   truth_in_pool=c["truth"][0] in set(pool))
        (BL / "pools" / f"{c['id']}.json").write_text(json.dumps(rec), "utf8")
        print(c["id"], c["path"], len(pool), "of", len(shas), "commits from", start, "| blobs fetched", fetched, "| culprit in pool", rec["truth_in_pool"], flush=True)


def merge():
    fr = json.loads((BL / "cases_frozen.json").read_text("utf8"))
    out = [json.loads((BL / "pools" / f"{c['id']}.json").read_text("utf8")) for c in fr["cases"]]
    (DATA / "blind_cases.json").write_text(json.dumps(dict(frozen_sha256=(BL / "cases_frozen.sha256").read_text().strip(), cases=out), indent=1), "utf8")
    print(len(out), "cases; culprit in pool", sum(c["truth_in_pool"] for c in out))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["select", "pools", "merge"])
    ap.add_argument("--n", type=int, default=30)
    ap.add_argument("--shard", type=int, default=0)
    ap.add_argument("--of", type=int, default=1)
    a = ap.parse_args()
    select(a.n) if a.cmd == "select" else pools(a.shard, a.of) if a.cmd == "pools" else merge()
