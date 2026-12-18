"""Rank the true origin under BM25 (fix as query) for every eligible fix; find the ones search cannot surface.

A case is 'search-hard' when the commits BM25 ranks above the true origin already exceed a 64k-token budget,
so a 64k retrieval arm can never show the model the right commit. Selection uses BM25 only, never a model."""
import json, math, sys
from collections import Counter
from pz import pack

src = sys.argv[1] if len(sys.argv) > 1 else "data/all_cases.json"
cases = json.load(open(src))["cases"]
TERMS = {}

def doc_terms(sha, block):
    if sha not in TERMS:
        TERMS[sha] = Counter(pack.terms(block))
    return TERMS[sha]

rows, failed = [], []
for c in cases:
    if c.get("decoy"):
        continue
    try:
        idmap, blk = pack.blocks(c)
    except RuntimeError as e:
        failed.append(c["id"])
        print("FAILED", c["id"], str(e)[:120], flush=True)
        continue
    pool = c["pool"]
    tfs = [doc_terms(s, blk[s]) for s in pool]
    lens = [sum(t.values()) for t in tfs]
    avg = sum(lens) / len(lens)
    df = Counter()
    for t in tfs:
        df.update(t.keys())
    q = Counter(pack.terms(pack.fix_block(c)))
    n = len(pool)
    scores = []
    for t, L in zip(tfs, lens):
        s = 0.0
        for w in q:
            f = t.get(w)
            if f:
                idf = math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5))
                s += idf * f * 2.4 / (f + 1.4 * (0.25 + 0.75 * L / avg))
        scores.append(s)
    order = sorted(range(n), key=lambda i: -scores[i])
    ti = min(pool.index(t) for t in c["truth"])
    rank = order.index(ti) + 1
    before = sum(pack.ntok(blk[pool[i]]) for i in order[:rank])
    rows.append(dict(id=c["id"], path=c["path"], kind=c["fix_kind"], named=c["named_in_text"], rank=rank, tokens_to_truth=before, pool=n))
    print(c["id"], c["fix_kind"], rank, before, flush=True)
json.dump(rows, open("data/search_hard.json", "w"), indent=0)
hard = [r for r in rows if r["tokens_to_truth"] > 64000]
print("failed", failed)
print(len(rows), "cases;", len(hard), "search-hard at 64k;", sum(r["tokens_to_truth"] > 128000 for r in rows), "at 128k;", sum(r["tokens_to_truth"] > 256000 for r in rows), "at 256k")
