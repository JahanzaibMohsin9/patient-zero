"""Experiment 2, Early warning: which recent commits will later need a fix?

For subsystem S and cutoff T:
  candidates = non-merge commits to S in (T - recent_days, T]
  history    = non-merge commits to S in [window_start, T - recent_days]
  truth      = candidates later named in a Fixes: tag by a commit to S after T (until --until)
Nothing after T enters any prompt. The answer key comes only from later commits.

python build_warning.py --cutoffs 2026-07-01,2026-09-01 --recent-days 61 fs/smb/server ...
"""

import argparse
import json
from datetime import date, timedelta
from pathlib import Path

from pz import gitx

DATA = Path(__file__).parent / "data"


def revs(path, since=None, until=None):
    args = ["rev-list", "--no-merges", "--reverse"]
    if since:
        args.append(f"--since={since}")
    if until:
        args.append(f"--until={until}")
    return [h for h in gitx.git(*args, "HEAD", "--", path).splitlines() if h]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--cutoffs", default="2026-07-01,2026-09-01")
    ap.add_argument("--recent-days", type=int, default=61)
    ap.add_argument("--window-start", default="2024-08-01")
    ap.add_argument("--until", default="2026-12-18")
    args = ap.parse_args()
    tasks = []
    for path in args.paths:
        for T in args.cutoffs.split(","):
            r0 = (date.fromisoformat(T) - timedelta(days=args.recent_days)).isoformat()
            cand = revs(path, r0, T)
            hist = [h for h in revs(path, args.window_start, r0)]
            later = gitx.git("log", "--no-merges", f"--since={T}", f"--until={args.until}", "--format=%H%x00%B%x01", "HEAD", "--", path)
            cset = set(cand)
            truth = {}
            for rec in later.split("\x01"):
                if "\x00" not in rec:
                    continue
                fix, body = rec.strip().split("\x00", 1)
                for prefix in gitx.FIXES.findall(body):
                    full = gitx.resolve(prefix)
                    if full in cset:
                        truth.setdefault(full, []).append(fix)
            tid = f"EW-{path.replace('/', '_')}-{T}"
            tasks.append(dict(id=tid, path=path, cutoff=T, recent_start=r0, window_start=args.window_start,
                              candidates=cand, history=hist, truth={k: v for k, v in truth.items()}))
            print(tid, "history", len(hist), "candidates", len(cand), "later fixed", len(truth), flush=True)
    (DATA / "warning.json").write_text(json.dumps(dict(args=vars(args), tasks=tasks), indent=1))
    n = sum(len(t["candidates"]) for t in tasks)
    k = sum(len(t["truth"]) for t in tasks)
    print("total candidates", n, "later fixed", k, f"base rate {k / max(n, 1):.3f}")


if __name__ == "__main__":
    main()
