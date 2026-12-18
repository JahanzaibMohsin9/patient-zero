"""Score the report-only experiments (no fix exists yet; the regression tracker's bisected culprit is the truth).

python score_reports.py data/release_cases.json release     -> data/scores_release.json, data/summary_release.json
python score_reports.py data/regz_cases.json dir            -> data/scores_dir.json, data/summary_dir.json

Arms scored: every saved Savant run for the case, plus "bm25-alone": BM25 ranking with the report as the query
and no model at all.
"""

import collections
import json
import sys
from pathlib import Path

from pz import pack
from score import norm, parse, quote_ok


def quote_check(c, quote, block):
    if c.get("kind") == "range":  # the quote is the commit's subject line
        q = norm(quote)
        return bool(q) and q in norm(block)
    return quote_ok(quote, block)

DATA = Path(__file__).parent / "data"


def bm25_alone(c, blk):
    pool = c["pool"]
    order = pack.bm25_rank(pack.fix_block(c), [blk[s] for s in pool])
    return [pool[i] for i in order[:5]]


def main():
    cases_file, tag = sys.argv[1], sys.argv[2]
    cases = json.loads(Path(cases_file).read_text("utf8"))["cases"]
    # Rule: the regression tracker's own housekeeping thread is not a user's report.
    excluded = [c["id"] for c in cases if "Thread for updating minor properties of tracked regressions" in c["report_subject"]]
    cases = [c for c in cases if c["id"] not in excluded]
    print("excluded (tracker housekeeping thread, not a report):", excluded)
    rows = []
    for c in cases:
        idmap, blk = pack.blocks(c)
        rev = {v: k for k, v in idmap.items()}
        truth = c["truth"][0]
        base = dict(case=c["id"], path=c.get("dir_hint", c["path"]), pool=len(c["pool"]), bisect=bool(c.get("bisect_mentioned")),
                    window="merge" if len(c["pool"]) > 3000 else "rc")
        top = bm25_alone(c, blk)
        rows.append(dict(base, arm="bm25-alone", hit1=top[:1] == [truth], hit3=truth in top[:3], hit5=truth in top, abstain=False,
                         quote_ok=None, prompt_tokens=0, seconds=0, truth_shown=True))
        for f in sorted((DATA / "runs" / c["id"]).glob("*.json")):
            rec = json.loads(f.read_text("utf8"))
            arm = rec["arm"] + ("" if rec["arm"] in ("whole", "fixonly") else f"{(rec.get('budget') or 0) // 1000}k")
            meta = rec.get("meta") or {}
            ans = parse(rec.get("content") or "")
            r = dict(base, arm=arm, prompt_tokens=meta.get("prompt_tokens") or 0, seconds=meta.get("seconds") or 0,
                     truth_shown=idmap[truth] in (rec.get("shown") or []), error=rec.get("error"))
            if ans is None:
                r.update(hit1=False, hit3=False, hit5=False, abstain=True, quote_ok=None, parse_error=True)
            elif rec["arm"] == "fixonly":
                sha = (ans.get("sha") or "").lower().strip()
                ok = len(sha) >= 7 and truth.startswith(sha)
                r.update(hit1=ok, hit3=ok, hit5=ok, abstain=bool(ans.get("abstain")), quote_ok=None)
            else:
                cands = ans.get("candidates") or []
                picks = [rev.get(x.get("id")) for x in cands]
                r.update(hit1=picks[:1] == [truth], hit3=truth in picks[:3], hit5=truth in picks[:5],
                         abstain=bool(ans.get("abstain")) or not picks,
                         quote_ok=bool(cands and picks[0] and quote_check(c, cands[0].get("quote", ""), blk[picks[0]])),
                         invented=sum(p is None for p in picks))
            rows.append(r)
    summ = []
    strata = collections.defaultdict(list)
    for r in rows:
        for s in ("all", r["window"], "bisect" if r["bisect"] else "no-bisect"):
            strata[(r["arm"], s)].append(r)
    for (arm, s), rs in sorted(strata.items()):
        n = len(rs)
        model = [x for x in rs if x["prompt_tokens"]]
        summ.append(dict(arm=arm, stratum=s, n=n, hit1=sum(x["hit1"] for x in rs), hit3=sum(x["hit3"] for x in rs),
                         hit5=sum(x["hit5"] for x in rs), abstain=sum(x["abstain"] for x in rs),
                         quote_ok=sum(bool(x.get("quote_ok")) for x in rs), truth_shown=sum(x["truth_shown"] for x in rs),
                         mean_tokens=round(sum(x["prompt_tokens"] for x in model) / len(model)) if model else 0,
                         mean_seconds=round(sum(x["seconds"] for x in model) / len(model), 1) if model else 0))
    (DATA / f"scores_{tag}.json").write_text(json.dumps(rows, indent=0))
    (DATA / f"summary_{tag}.json").write_text(json.dumps(summ, indent=0))
    print(f"{'arm':12} {'stratum':10} {'n':>4} {'hit1':>5} {'hit3':>5} {'hit5':>5} {'none':>5} {'quote':>5} {'shown':>5} {'tokens':>9} {'sec':>6}")
    for s in summ:
        print(f"{s['arm']:12} {s['stratum']:10} {s['n']:4} {s['hit1']:5} {s['hit3']:5} {s['hit5']:5} {s['abstain']:5} {s['quote_ok']:5} {s['truth_shown']:5} {s['mean_tokens']:9} {s['mean_seconds']:6}")


if __name__ == "__main__":
    main()
