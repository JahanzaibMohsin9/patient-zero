"""Where does the true origin rank under BM25 with different queries? No model calls."""
import json, statistics
from pz import pack, gitx
cs = json.load(open("data/cases.json"))["cases"]
rows = []
for c in cs:
    idmap, blk = pack.blocks(c)
    pool = c["pool"]; docs = [blk[s] for s in pool]
    fixfull = pack.fix_block(c)
    msg_only = gitx.clean_message(gitx.message(c["fix"]))
    def rank_and_cov(q):
        order = pack.bm25_rank(q, docs)
        r = min(order.index(pool.index(t)) for t in c["truth"]) + 1
        # tokens before truth in rank order (approx 3.6 chars/token)
        toks = sum(len(docs[i]) for i in order[: r]) / 3.6
        return r, int(toks)
    rd, td = rank_and_cov(fixfull)
    rm, tm = rank_and_cov(msg_only)
    total = int(sum(len(d) for d in docs) / 3.6)
    rows.append(dict(id=c["id"], kind=c["fix_kind"], named=c["named_in_text"], pool=len(pool), total_tok=total, rank_diff=rd, tok_to_truth_diff=td, rank_msg=rm, tok_to_truth_msg=tm))
    print(c["id"], c["fix_kind"], len(pool), total, "diff-q rank", rd, td, "| msg-q rank", rm, tm, flush=True)
json.dump(rows, open("data/ranks.json", "w"), indent=0)
for key in ("tok_to_truth_diff", "tok_to_truth_msg"):
    v = [r[key] for r in rows]
    print(key, "within 64k:", sum(x <= 64000 for x in v), "within 128k:", sum(x <= 128000 for x in v), "within 256k:", sum(x <= 256000 for x in v), "of", len(v))
print("mean total tokens", statistics.mean(r["total_tok"] for r in rows), "max", max(r["total_tok"] for r in rows))
