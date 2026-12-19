"""Blind benchmark, the parts that need no model: which commits each retrieval method would show, whether the
culprit is among them, and BM25's own ranking. Deterministic; run after regz/build_blind.py merge.

python blind_offline.py      # writes data/evidence/blind_offline.json
"""

import json
from pathlib import Path

from pz import pack

ROOT = Path(__file__).resolve().parent
ARMS = [("bm25", 64000), ("bm25", 256000), ("mq", 256000), ("recent", 64000), ("recent", 256000)]


def main():
    cases = json.loads((ROOT / "data" / "blind_cases.json").read_text("utf8"))["cases"]
    out = {}
    for c in cases:
        idmap, blk = pack.blocks(c)
        truth = c["truth"][0]
        rec = dict(pool=len(c["pool"]), truth_in_pool=truth in set(c["pool"]), whole_tokens_est=sum(pack.ntok(blk[s]) for s in c["pool"]), arms={})
        for arm, budget in ARMS:
            chosen, _, _ = pack.select(c, arm, budget)
            rec["arms"][f"{arm}{budget // 1000}k"] = dict(shown=len(chosen), truth_in_input=truth in set(chosen))
        ranked = [c["pool"][i] for i in pack.bm25_rank(pack.fix_block(c), [blk[s] for s in c["pool"]])]
        rec["bm25_top"] = ranked[:10]
        rec["bm25_truth_rank"] = ranked.index(truth) + 1 if truth in ranked else None
        out[c["id"]] = rec
        print(c["id"], c["path"], rec["pool"], "in pool" if rec["truth_in_pool"] else "NOT in pool",
              {k: v["truth_in_input"] for k, v in rec["arms"].items()}, "bm25 rank", rec["bm25_truth_rank"], flush=True)
    (ROOT / "data" / "evidence" / "blind_offline.json").write_text(json.dumps(out, indent=1, sort_keys=True), "utf8")
    n = len(out)
    print("cases", n, "culprit in full pool", sum(v["truth_in_pool"] for v in out.values()))
    for a in out[next(iter(out))]["arms"]:
        print(a, sum(v["arms"][a]["truth_in_input"] for v in out.values()))


if __name__ == "__main__":
    main()
