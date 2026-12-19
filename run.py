"""Run arms over cases and save every request summary and raw answer.

python run.py --arms whole,bm25,filehist,fixonly --orders chrono [--only PZ-ABC123,...] [--limit 5]
"""

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from pz import pack, savant

ROOT = Path(__file__).parent
RUNS = ROOT / "data" / "runs"


def out_path(case, arm, budget, order, effort):
    tag = f"{arm}" if arm in ("whole", "fixonly", "scan", "nocul") else f"{arm}{budget // 1000}k"
    return RUNS / case["id"] / f"{tag}-{order}-{effort}.json"


def run_one(case, arm, budget, order, effort):
    out = out_path(case, arm, budget, order, effort)
    if out.exists():
        rec = json.loads(out.read_text("utf8"))
        if rec.get("content"):
            return out, "cached"
    body, info = pack.build(case, arm, budget, order)
    content, meta = savant.call(body, info["est_tokens"], effort=effort)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(dict(case=case["id"], arm=arm, budget=budget, order=order, content=content, meta=meta, **info), indent=1),
        "utf8",
    )
    return out, f"{meta.get('prompt_tokens') or meta.get('error')} tok, {meta.get('seconds')}s"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arms", default="whole,bm25,filehist,fixonly")
    ap.add_argument("--orders", default="chrono")
    ap.add_argument("--budget", type=int, default=64000)
    ap.add_argument("--effort", default="high")
    ap.add_argument("--only", default="")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--cases", default=str(ROOT / "data" / "cases.json"))
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()
    cases = json.loads(Path(args.cases).read_text("utf8"))["cases"]
    if args.only:
        keep = set(args.only.split(","))
        cases = [c for c in cases if c["id"] in keep]
    if args.limit:
        cases = cases[: args.limit]
    jobs = [
        (c, a, args.budget, o, args.effort)
        for c in cases
        for a in args.arms.split(",")
        for o in (args.orders.split(",") if a != "fixonly" else ["chrono"])
    ]
    print(len(jobs), "jobs", flush=True)
    with ThreadPoolExecutor(args.workers) as ex:
        futs = {ex.submit(run_one, *j): j for j in jobs}
        for f in as_completed(futs):
            j = futs[f]
            try:
                out, msg = f.result()
                print(j[0]["id"], j[1], j[3], msg, flush=True)
            except Exception as e:  # keep going; failures are recorded by absence
                print(j[0]["id"], j[1], j[3], "FAILED", repr(e)[:300], flush=True, file=sys.stderr)


if __name__ == "__main__":
    main()
