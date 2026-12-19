"""Freeze everything the offline evaluator needs from the kernel clone. No model calls.

python prepare_evidence.py

Writes data/evidence/:
  blocks.jsonl.gz   for every (case, commit) that any method named, plus each case's culprit: the exact text of that
                    commit as it appeared in the prompt (id label, date, message, diff or one-line record).
                    Quotes are verified against these blocks.
  truth.json        culprit subjects per case (used by the memory-check scoring).
  bm25_alone.json   BM25 ranking of the whole candidate pool with the report as the query (top 10 per case), no model.
  leak_audit.json   per-case information-leakage checks (see evaluate.py --help-rules / RESULTS.md).

Needs the kernel clone (PZ_REPO) and the commit cache in data/commits (rebuilt from the clone if missing).
"""

import gzip
from datetime import datetime
import json
import re
from pathlib import Path

from pz import gitx, pack
from score import parse

ROOT = Path(__file__).parent
DATA = ROOT / "data"
OUT = DATA / "evidence"
EXPERIMENTS = {"fix": "cases.json", "dir": "regz_cases.json", "range": "release_cases.json", "blind": "blind_cases.json"}


def named_shas(case, idmap):
    rev = {v: k for k, v in idmap.items()}
    out = set(case["truth"])
    d = DATA / "runs" / case["id"]
    if d.exists():
        for f in d.glob("*.json"):
            rec = json.loads(f.read_text("utf8"))
            ans = parse(rec.get("content") or "") or {}
            for c in ans.get("candidates") or []:
                s = rev.get(str(c.get("id", "")).strip())
                if s:
                    out.add(s)
    return out


def code_lines(block):
    """Distinctive changed lines of a commit as it was shown, for the leakage audit."""
    out = set()
    for ln in block.splitlines():
        if ln[:1] in "+-" and not ln.startswith(("+++", "---")):
            t = re.sub(r"\s+", " ", ln[1:].strip())
            if len(t) >= 25 and not t.startswith(("/*", "*", "//")):
                out.add(t)
    return out


def leak_audit(case, blk):
    rep = re.sub(r"\s+", " ", case["report_subject"] + " " + case["report"])
    t = case["truth"][0]
    tb = blk[t] if t in blk else pack.commit_block(t, "C0", [case["path"]])
    quoted = sorted(l for l in code_lines(tb) if l in rep)
    pool = case["pool"]
    return dict(
        subject_in_report=case["truth_subject"].lower() in rep.lower(),
        sha_in_report=bool(re.search(t[:8], rep)),
        quotes_culprit_code=len(quoted),
        quoted_lines=quoted[:3],
        bisect_mentioned=bool(case.get("bisect_mentioned")),
        culprit_before_report=datetime.fromisoformat(case["truth_date"]) < datetime.fromisoformat(case["report_date"]),
        pool_position=round(pool.index(t) / max(1, len(pool) - 1), 3) if t in pool else None,
    )


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    blocks, truth, bm25, leaks = {}, {}, {}, {}
    for exp, fname in EXPERIMENTS.items():
        if not (DATA / fname).exists():
            continue
        cases = json.loads((DATA / fname).read_text("utf8"))["cases"]
        for i, c in enumerate(cases):
            idmap, blk = pack.blocks(c)
            for s in named_shas(c, idmap):
                if s in blk:
                    blocks[f"{c['id']}|{s}"] = blk[s]
            truth[c["id"]] = [dict(sha=t, subject=gitx.meta(t)["subject"]) for t in c["truth"]]
            if exp in ("dir", "range", "blind"):
                pool = c["pool"]
                order = [pool[j] for j in pack.bm25_rank(pack.fix_block(c), [blk[s] for s in pool])]
                t0 = c["truth"][0]
                bm25[c["id"]] = dict(top=order[:10], truth_rank=order.index(t0) + 1 if t0 in order else None)
                if exp == "dir":
                    leaks[c["id"]] = leaks["RB-" + c["id"][3:]] = leak_audit(c, blk)
                if exp == "blind":
                    leaks[c["id"]] = leak_audit(c, blk)
            if i % 20 == 0:
                print(exp, i, len(cases), flush=True)
    with gzip.open(OUT / "blocks.jsonl.gz", "wt", encoding="utf8") as f:
        for k, v in sorted(blocks.items()):
            f.write(json.dumps({"key": k, "text": v}) + "\n")
    (OUT / "truth.json").write_text(json.dumps(truth, indent=0))
    (OUT / "bm25_alone.json").write_text(json.dumps(bm25, indent=0))
    (OUT / "leak_audit.json").write_text(json.dumps(leaks, indent=1))
    print("blocks", len(blocks), "cases", len(truth), "bm25", len(bm25), "leak", len(leaks))


if __name__ == "__main__":
    main()
