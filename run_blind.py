"""Run the blind benchmark as pools become ready (regz/build_blind.py pools writes data/blind/pools/<id>.json).

python run_blind.py

For each frozen case, once its pool exists: the report-only control, the full history, BM25 at 64k and 256k,
multi-query BM25 + recency at 256k, the iterative pair (scan, then 256k of the diffs it chose) and, once the dense
ranking is computed, the hybrid BM25 + embeddings arm at 256k. One process, so savant.py's in-flight limits hold.
Every request and response is saved under data/runs/<id>/ exactly as for the other benchmarks.
"""

import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import run
from pz import pack

ROOT = Path(__file__).resolve().parent
BL = ROOT / "data" / "blind"
LOCK = threading.Lock()


def log(*a):
    with LOCK:
        print(time.strftime("%H:%M:%S"), *a, flush=True)


def job(case, arm, budget):
    try:
        out, msg = run.run_one(case, arm, budget, "chrono", "high")
        log(case["id"], arm, budget, msg)
    except Exception as e:  # recorded by absence; a rerun retries
        log(case["id"], arm, budget, "FAILED", repr(e)[:300])


def embed(case):
    import embed_rank  # noqa: F401  (heavy import, only here)
    from sentence_transformers import SentenceTransformer
    global _M
    if "_M" not in globals():
        _M = SentenceTransformer(embed_rank.MODEL, device="cpu")
    f = embed_rank.OUT / f"{case['id']}.json"
    if f.exists():
        return
    embed_rank.OUT.mkdir(parents=True, exist_ok=True)
    idmap, blk = pack.blocks(case)
    docs = [blk[s].split("\n", 1)[1][:2000] for s in case["pool"]]
    q = "Represent this sentence for searching relevant passages: " + case["report_subject"] + "\n" + case["report"][:3000]
    dv = _M.encode(docs, batch_size=32, normalize_embeddings=True, show_progress_bar=False)
    qv = _M.encode([q], normalize_embeddings=True)[0]
    sim = dv @ qv
    ranked = [case["pool"][i] for i in sorted(range(len(docs)), key=lambda i: -float(sim[i]))]
    f.write_text(json.dumps(dict(model=embed_rank.MODEL, ranked=ranked)), "utf8")


def main():
    frozen = [c["id"] for c in json.loads((BL / "cases_frozen.json").read_text("utf8"))["cases"]]
    seen = set()
    ex = ThreadPoolExecutor(8)
    second = []
    while True:
        for cid in frozen:
            f = BL / "pools" / f"{cid}.json"
            if cid in seen or not f.exists():
                continue
            seen.add(cid)
            c = json.loads(f.read_text("utf8"))
            log("pool ready", cid, len(c["pool"]), "commits")
            for arm, budget in [("whole", 0), ("fixonly", 0), ("scan", 0), ("bm25", 256000), ("bm25", 64000), ("mq", 256000)]:
                ex.submit(job, c, arm, budget)
            second.append(c)
        # second wave: iter after its scan, hyb after its embedding
        for c in list(second):
            scan = run.out_path(c, "scan", 0, "chrono", "high")
            if scan.exists() and not json.loads(scan.read_text("utf8")).get("content"):
                log(c["id"], "scan failed: iter skipped (counts as a failure); hyb still runs")
                try:
                    embed(c)
                    ex.submit(job, c, "hyb", 256000)
                except Exception as e:
                    log(c["id"], "embed FAILED", repr(e)[:200])
                second.remove(c)
                continue
            if scan.exists() and json.loads(scan.read_text("utf8")).get("content"):
                try:
                    embed(c)
                except Exception as e:
                    log(c["id"], "embed FAILED", repr(e)[:200])
                    continue
                ex.submit(job, c, "iter", 256000)
                ex.submit(job, c, "hyb", 256000)
                second.remove(c)
        if len(seen) == len(frozen) and not second:
            break
        time.sleep(30)
    ex.shutdown(wait=True)
    log("done")


if __name__ == "__main__":
    sys.exit(main())
