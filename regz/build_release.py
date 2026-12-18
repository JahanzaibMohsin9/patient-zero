"""Experiment 3, Bisect a release: find the culprit among EVERY commit in the bisect range, from the report alone.

For each regression in data/regz_cases.json:
  bad  = the first tag (release or -rc) that contains the culprit
  good = the previous final release (for a merge-window culprit) or the previous -rc tag
  pool = every non-merge commit in good..bad, as a one-line record:
         id | subject | files touched | first sentence of the message
Commit ids are random per case. No diffs: this is the range `git bisect` would search.

python regz/build_release.py
"""

import json
import random
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pz import gitx  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CACHE = DATA / "ranges"
TAG = re.compile(r"^v(\d+)\.(\d+)(?:-rc(\d+))?$")


def tags():
    out = []
    for t in gitx.git("tag", "-l", "v*").split():
        m = TAG.match(t)
        if m:
            out.append(((int(m.group(1)), int(m.group(2)), int(m.group(3)) if m.group(3) else 99), t))
    return sorted(out)


_FIRST = {}


def first_tag(sha, all_tags):
    """The first tag (in version order) whose range prev..tag holds sha. Built once from consecutive tags."""
    if not _FIRST:
        recent = [(k, t) for k, t in all_tags if (k[0], k[1]) >= (6, 10)]
        for (pk, pt), (k, t) in zip(recent, recent[1:]):
            for h in gitx.git("rev-list", f"{pt}..{t}").split():
                _FIRST.setdefault(h, (k, t))
    return _FIRST.get(sha, (None, None))


def range_for(sha, all_tags):
    key, bad = first_tag(sha, all_tags)
    if not bad:
        return None, None
    major, minor, rc = key
    if rc in (1, 99):  # merge window or final: last good is the previous final release
        prev = [t for k, t in all_tags if k[2] == 99 and (k[0], k[1]) < (major, minor)]
    else:
        prev = [t for k, t in all_tags if (k[0], k[1]) == (major, minor) and k[2] == rc - 1]
    return (prev[-1] if prev else None), bad


def first_sentence(body):
    body = gitx.clean_message(body)
    body = re.sub(r"\s+", " ", body).strip()
    m = re.match(r"(.{20,220}?[.!?])\s", body + " ")
    return (m.group(1) if m else body[:200]).strip()


def records(good, bad):
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / f"{good}..{bad}.json"
    if f.exists():
        return json.loads(f.read_text("utf8"))
    out = subprocess.run(
        ["git", "-C", gitx.REPO, "log", "--no-merges", "--reverse", "--format=%x01%H%x00%cI%x00%s%x00%b%x00", "--name-only", f"{good}..{bad}"],
        capture_output=True,
    ).stdout.decode("utf-8", errors="replace")
    recs = []
    for chunk in out.split("\x01")[1:]:
        parts = chunk.split("\x00")
        if len(parts) < 5:
            continue
        sha, date, subject, body, names = parts[0], parts[1], parts[2], parts[3], parts[4]
        files = [n for n in names.split("\n") if n.strip()]
        recs.append(dict(sha=sha, date=date[:10], subject=gitx.SHA_REF.sub("<a commit>", subject), files=files, summary=first_sentence(body)))
    f.write_text(json.dumps(recs), "utf8")
    return recs


def main():
    all_tags = tags()
    cases = json.loads((DATA / "regz_cases.json").read_text("utf8"))["cases"]
    plan, skipped = [], {}
    for c in cases:
        good, bad = range_for(c["truth"][0], all_tags)
        if not good:
            skipped["no tag range"] = skipped.get("no tag range", 0) + 1
            continue
        plan.append((c, good, bad))
    ranges = sorted({(g, b) for _, g, b in plan})
    print(len(ranges), "ranges:", ranges, flush=True)
    with ThreadPoolExecutor(4) as ex:
        list(ex.map(lambda gb: records(*gb), ranges))
    out = []
    for c, good, bad in plan:
        recs = records(good, bad)
        shas = [r["sha"] for r in recs]
        if c["truth"][0] not in shas:
            skipped["culprit not in range"] = skipped.get("culprit not in range", 0) + 1
            continue
        out.append(dict({k: v for k, v in c.items() if k != "pool"}, id=c["id"].replace("RG-", "RB-"), kind="range",
                        good=good, bad=bad, pool=shas, dir_hint=c["path"]))
        print(out[-1]["id"], good, bad, len(shas), flush=True)
    (DATA / "release_cases.json").write_text(json.dumps(dict(skipped=skipped, cases=out), indent=1))
    print(len(out), "cases; skipped", skipped)


if __name__ == "__main__":
    main()
