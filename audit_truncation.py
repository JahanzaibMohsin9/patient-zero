"""Diff truncation audit. pz/pack.py caps each commit's diff at 24,000 characters (pz/gitx.patch appends
"[diff truncated here: N more lines not shown]"). This records, for every primary-benchmark case, how many pool
commits were cut, how many of the commits each method was shown were cut, and whether the culprit itself was cut.

python audit_truncation.py      # reads the local commit cache, writes data/evidence/truncation.json
"""

import hashlib
import json
from pathlib import Path

from pz import pack

ROOT = Path(__file__).resolve().parent
MARK = "more lines not shown]"


def main():
    cases = [c for c in json.loads((ROOT / "data" / "regz_cases.json").read_text("utf8"))["cases"]]
    out = {}
    for c in cases:
        paths = [c["path"]]
        tag = hashlib.sha1("|".join(paths).encode()).hexdigest()[:8]
        cut = {}
        for s in c["pool"]:
            f = pack.CACHE / f"{s}-{tag}.txt"
            cut[s] = f.exists() and MARK in f.read_text("utf8", errors="replace")
        idmap = pack.ids_for(c)
        rev = {v: k for k, v in idmap.items()}
        arms = {}
        for arm, fn in [("whole", "whole-chrono-high"), ("bm25256k", "bm25256k-chrono-high"), ("bm2564k", "bm2564k-chrono-high"), ("recent64k", "recent64k-chrono-high")]:
            p = ROOT / "data" / "runs" / c["id"] / f"{fn}.json"
            if p.exists():
                shown = [rev.get(i, i) for i in json.loads(p.read_text("utf8")).get("shown") or []]
                arms[arm] = dict(shown=len(shown), truncated=sum(cut.get(s, False) for s in shown))
        truth = c["truth"][0]
        out[c["id"]] = dict(pool=len(c["pool"]), pool_truncated=sum(cut.values()), culprit_truncated=bool(cut.get(truth)), arms=arms)
        print(c["id"], out[c["id"]]["pool_truncated"], "/", len(c["pool"]), "culprit cut" if cut.get(truth) else "", flush=True)
    (ROOT / "data" / "evidence" / "truncation.json").write_text(json.dumps(out, indent=1, sort_keys=True), "utf8")
    print("cases", len(out), "with any cut", sum(1 for v in out.values() if v["pool_truncated"]),
          "commits cut", sum(v["pool_truncated"] for v in out.values()), "of", sum(v["pool"] for v in out.values()),
          "culprits cut", sum(v["culprit_truncated"] for v in out.values()))


if __name__ == "__main__":
    main()
