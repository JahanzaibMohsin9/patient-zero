"""Dense retrieval for the hybrid baseline: rank every pool commit by embedding similarity to the report.
Model: BAAI/bge-small-en-v1.5 (384 dimensions, 512-token inputs) on CPU. Each commit is embedded from the first
2,000 characters of its block as shown to Savant (subject, message and the start of its diff); the query is the
report with bge's retrieval instruction. pz/pack.py arm "hyb" fuses this ranking with BM25 (reciprocal rank fusion).

python embed_rank.py            # writes data/embed/<case>.json for every blind case
"""

import json
import sys
from pathlib import Path

from pz import pack

ROOT = Path(__file__).resolve().parent
MODEL = "BAAI/bge-small-en-v1.5"
OUT = ROOT / "data" / "embed"


def main():
    from sentence_transformers import SentenceTransformer
    m = SentenceTransformer(MODEL, device="cpu")
    OUT.mkdir(parents=True, exist_ok=True)
    cases = json.loads((ROOT / "data" / sys.argv[1] if len(sys.argv) > 1 else ROOT / "data" / "blind_cases.json").read_text("utf8"))["cases"]
    for c in cases:
        f = OUT / f"{c['id']}.json"
        if f.exists():
            continue
        idmap, blk = pack.blocks(c)
        docs = [blk[s].split("\n", 1)[1][:2000] for s in c["pool"]]
        q = "Represent this sentence for searching relevant passages: " + c["report_subject"] + "\n" + c["report"][:3000]
        dv = m.encode(docs, batch_size=32, normalize_embeddings=True, show_progress_bar=False)
        qv = m.encode([q], normalize_embeddings=True)[0]
        sim = dv @ qv
        order = sorted(range(len(docs)), key=lambda i: -float(sim[i]))
        ranked = [c["pool"][i] for i in order]
        t = c["truth"][0]
        f.write_text(json.dumps(dict(model=MODEL, ranked=ranked)), "utf8")
        print(c["id"], len(docs), "dense rank of culprit", ranked.index(t) + 1 if t in ranked else None, flush=True)


if __name__ == "__main__":
    main()
