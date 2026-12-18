"""Score every saved run against the hidden Fixes: targets. Exact match only.

Writes data/scores.json (one row per run) and data/summary.json (per arm, per stratum).
"""

import json
import re
from collections import defaultdict
from pathlib import Path

from pz import blame, gitx, pack

ROOT = Path(__file__).parent
DATA = ROOT / "data"


def norm(line):
    return re.sub(r"\s+", " ", line.strip())


def quote_ok(quote, block):
    """Every non-empty quoted line must appear in that commit's text (whitespace-insensitive)."""
    hay = {norm(l) for l in block.splitlines()}
    hay_nosign = {h[1:].strip() for h in hay if h[:1] in "+- "}
    lines = [norm(l) for l in quote.splitlines() if norm(l)]
    if not lines:
        return False
    return all(l in hay or l.lstrip("+- ").strip() in hay_nosign for l in lines)


def parse(content):
    if not content:
        return None
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", content, re.S)
        try:
            return json.loads(m.group(0)) if m else None
        except json.JSONDecodeError:
            return None


def score_model_run(case, rec, idmap, blk):
    truth_ids = {idmap[t] for t in case["truth"]}
    ans = parse(rec.get("content"))
    row = dict(
        case=case["id"],
        arm=rec["arm"] if rec["arm"] in ("whole", "fixonly") else f"{rec['arm']}{rec['budget'] // 1000}k",
        order=rec["order"],
        prompt_tokens=rec["meta"].get("prompt_tokens"),
        seconds=rec["meta"].get("seconds"),
        n_commits=rec.get("n_commits"),
        truth_shown=bool(truth_ids & set(rec.get("shown", []))) if rec["arm"] != "fixonly" else False,
        error=rec["meta"].get("error"),
    )
    if ans is None:
        row.update(parsed=False, hit1=False, hit3=False, abstain=False, top=[], quote_verified=None, invalid_ids=0)
        return row
    if rec["arm"] == "fixonly":
        sha = (ans.get("sha") or "").lower().strip()
        subj = norm(ans.get("subject") or "").lower()
        truth_subjects = {norm(gitx.meta(t)["subject"]).lower() for t in case["truth"]}
        hit = (len(sha) >= 7 and any(t.startswith(sha) for t in case["truth"])) or (subj and subj in truth_subjects)
        row.update(parsed=True, hit1=bool(hit), hit3=bool(hit), abstain=bool(ans.get("abstain")), top=[sha], quote_verified=None, invalid_ids=0)
        return row
    cands = ans.get("candidates") or []
    shown = set(rec.get("shown", []))
    ids = [c.get("id", "").strip() for c in cands]
    rev = {v: k for k, v in idmap.items()}
    top_ok = None
    if cands and ids[0] in rev:
        top_ok = quote_ok(cands[0].get("quote", ""), blk[rev[ids[0]]])
    row.update(
        parsed=True,
        abstain=bool(ans.get("abstain")) or not cands,
        top=ids[:3],
        hit1=bool(ids) and ids[0] in truth_ids,
        hit3=bool(truth_ids & set(ids[:3])),
        quote_verified=top_ok,
        invalid_ids=sum(1 for i in ids if i not in shown),
        top_confidence=cands[0].get("confidence") if cands else None,
    )
    return row


BLAME = json.loads((DATA / "blame.json").read_text("utf8")) if (DATA / "blame.json").exists() else {}


def main():
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default=str(DATA / "cases.json"))
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    cases = json.loads(Path(args.cases).read_text("utf8"))["cases"]
    rows = []
    for case in cases:
        idmap, blk = pack.blocks(case)
        for f in sorted((DATA / "runs" / case["id"]).glob("*.json")) if (DATA / "runs" / case["id"]).exists() else []:
            rec = json.loads(f.read_text("utf8"))
            row = score_model_run(case, rec, idmap, blk)
            if case.get("decoy"):  # the right answer is "not in this history"
                row["hit1"] = row["hit3"] = bool(row["abstain"])
            rows.append(dict(row, fix_kind=case.get("fix_kind", case.get("kind")), path=case["path"], pool=len(case["pool"]), age=case.get("truth_age_days"), decoy=bool(case.get("decoy")), named=case.get("named_in_text", case.get("bisect_mentioned"))))
        # blame baselines (no model); a report has no fix to blame
        for mode in (("bszz", "context") if case.get("fix") else ()):
            ranked = BLAME[case["id"]][mode] if case["id"] in BLAME else blame.rank(case["fix"], mode)
            top = [idmap.get(s, "outside:" + s[:12]) for s in ranked[:3]]
            truth_ids = {idmap[t] for t in case["truth"]}
            in_window = [t for t in top if not t.startswith("outside:")]
            hit1 = (not in_window) if case.get("decoy") else (bool(top) and top[0] in truth_ids)
            hit3 = (not in_window) if case.get("decoy") else bool(truth_ids & set(top))
            rows.append(
                dict(case=case["id"], arm=f"blame-{mode}", order="-", parsed=True, abstain=not ranked, top=top,
                     hit1=hit1, hit3=hit3, fix_kind=case["fix_kind"], decoy=bool(case.get("decoy")), named=case.get("named_in_text"),
                     path=case["path"], pool=len(case["pool"]), age=case["truth_age_days"], prompt_tokens=0)
            )
    (DATA / f"scores{args.out}.json").write_text(json.dumps(rows, indent=1))

    groups = defaultdict(list)
    for r in rows:
        strata = ("decoy",) if r.get("decoy") else ("all", r["fix_kind"], r["path"], "named" if r.get("named") else "unnamed")
        for stratum in strata:
            groups[(r["arm"], r["order"], stratum)].append(r)
    summary = []
    for (arm, order, stratum), rs in sorted(groups.items()):
        n = len(rs)
        summary.append(dict(arm=arm, order=order, stratum=stratum, n=n,
                            hit1=sum(r["hit1"] for r in rs), hit3=sum(r["hit3"] for r in rs),
                            abstain=sum(r["abstain"] for r in rs),
                            truth_shown=sum(1 for r in rs if r.get("truth_shown")),
                            quote_verified=sum(1 for r in rs if r.get("quote_verified")),
                            mean_tokens=round(sum(r.get("prompt_tokens") or 0 for r in rs) / n)))
    (DATA / f"summary{args.out}.json").write_text(json.dumps(summary, indent=1))
    print(f"{'arm':16} {'order':7} {'stratum':14} {'n':>3} {'hit1':>5} {'hit3':>5} {'abst':>5} {'shown':>5} {'quote':>5} {'tokens':>9}")
    for s in summary:
        print(f"{s['arm']:16} {s['order']:7} {s['stratum']:14} {s['n']:3} {s['hit1']:5} {s['hit3']:5} {s['abstain']:5} {s['truth_shown']:5} {s['quote_verified']:5} {s['mean_tokens']:9}")


if __name__ == "__main__":
    main()
