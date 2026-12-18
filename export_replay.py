"""Build docs/replay.json for the static page.

The viewer replays report-only cases (experiment 3: a user's regression report against every commit in the
release range). The results section carries all three experiments' summaries.

python export_replay.py --show RB-AAA,RB-BBB,...   (default: data/page.json "featured")
"""

import argparse
import json
import re
from datetime import datetime
from pathlib import Path

from pz import gitx, pack
from score import parse
from score_reports import quote_check

ROOT = Path(__file__).parent
DATA = ROOT / "data"
BINS = 160


EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")


def redact(text):
    return EMAIL.sub("<email>", text)


def load(name):
    return json.loads((DATA / name).read_text("utf8"))


def run(case_id, name):
    f = DATA / "runs" / case_id / name
    return json.loads(f.read_text("utf8")) if f.exists() else None


def ts(d):
    return datetime.fromisoformat(d.replace("Z", "+00:00")).timestamp()


def pick(c, rec, idmap, blk, recs):
    if not rec:
        return None
    ans = parse(rec.get("content") or "")
    if not ans or not ans.get("candidates"):
        return dict(abstain=True)
    rev = {v: k for k, v in idmap.items()}
    out = []
    for cand in ans["candidates"][:5]:
        sha = rev.get(cand.get("id"))
        if not sha:
            out.append(dict(id=cand.get("id"), invented=True))
            continue
        r = recs[sha]
        out.append(dict(id=cand["id"], sha=sha, subject=r["subject"], date=r["date"], files=r["files"][:4], more=max(0, len(r["files"]) - 4),
                        reason=cand.get("reason", ""), confidence=cand.get("confidence"), verified=quote_check(c, cand.get("quote", ""), blk[sha]),
                        right=sha == c["truth"][0]))
    return dict(abstain=False, summary=ans.get("bug_summary", ""), candidates=out,
                tokens=(rec.get("meta") or {}).get("prompt_tokens"), seconds=(rec.get("meta") or {}).get("seconds"),
                shown=len(rec.get("shown") or []))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--show", default="")
    args = ap.parse_args()
    meta = load("page.json")
    cases = {c["id"]: c for c in load("release_cases.json")["cases"]}
    scores = load("scores_release.json")
    show = [s for s in args.show.split(",") if s] or meta["featured"]
    out = []
    for cid in show:
        c = cases[cid]
        idmap, blk = pack.blocks(c)
        recs = pack._RANGES[f"{c['good']}..{c['bad']}"]
        dates = [ts(recs[s]["date"] + "T12:00:00+00:00") for s in c["pool"]]
        t0, t1 = min(dates), max(dates)
        hist = [0] * BINS
        for d in dates:
            hist[min(BINS - 1, int((d - t0) / max(1, t1 - t0) * BINS))] += 1

        def pos(sha):
            return round((ts(recs[sha]["date"] + "T12:00:00+00:00") - t0) / max(1, t1 - t0), 4) if sha in recs else None

        whole = pick(c, run(cid, "whole-chrono-high.json"), idmap, blk, recs)
        search = pick(c, run(cid, "bm2564k-chrono-high.json"), idmap, blk, recs)
        for p in (whole, search):
            for cand in (p or {}).get("candidates", []):
                if cand.get("sha"):
                    cand["pos"] = pos(cand["sha"])
        truth = c["truth"][0]
        tr = recs[truth]
        verdicts = []
        for arm, label in meta["verdict_arms"]:
            r = next((x for x in scores if x["case"] == cid and x["arm"] == arm), None)
            if r:
                verdicts.append(dict(name=label, ok=bool(r["hit1"]),
                                     text="first pick is the culprit" if r["hit1"] else ("in its top 5" if r["hit5"] else ("no answer" if r["abstain"] else "culprit not in its top 5"))))
        out.append(dict(
            id=cid, short=meta.get("short", {}).get(cid, c["report_subject"][:50]), area=c["dir_hint"],
            report_subject=redact(c["report_subject"]), report=redact(c["report"][:6000]), report_date=c["report_date"][:10], report_url=c["report_url"],
            good=c["good"], bad=c["bad"], n=len(c["pool"]), first_date=recs[c["pool"][0]]["date"], last_date=recs[c["pool"][-1]]["date"],
            hist=hist, whole=whole, search=search,
            truth=dict(id=idmap[truth], sha=truth, subject=tr["subject"], date=tr["date"], files=tr["files"][:4], pos=pos(truth)),
            verdicts=verdicts,
        ))
    rel = {(r["arm"], r["stratum"]): r for r in load("summary_release.json")}
    fx = {(r["arm"], r["stratum"]): r for r in load("summary.json") if r.get("order") in ("chrono", "-")}
    mw, wa = rel[("whole", "merge")], rel[("whole", "all")]
    figures = [
        [f"{mw['hit1']}/{mw['n']}", "merge-window regressions where Savant's first pick was the bisected culprit, from the report alone"],
        [f"{mw['hit5']}/{mw['n']}", "with the culprit in Savant's top five"],
        [f"{mw['mean_tokens'] / 1e6:.2f}M", f"input tokens per request: 11,404 to 16,418 commits read at once, {mw['mean_seconds']:.0f} s on average"],
        [f"{fx[('whole', 'all')]['hit1']}/{fx[('whole', 'all')]['n']}", f"fixes traced to the developer's own Fixes: tag (git blame: {fx[('blame-context', 'all')]['hit1']}/{fx[('blame-context', 'all')]['n']})"],
    ]
    page = dict(meta["page"], figures=figures, cases=out, experiments=meta["experiments"])
    for e in page["experiments"]:
        e["summary"] = load(e["summary_file"])
    (ROOT / "docs" / "replay.json").write_text(json.dumps(page, indent=0), "utf8")
    print("wrote docs/replay.json with", len(out), "cases,", round((ROOT / "docs" / "replay.json").stat().st_size / 1024), "KB")


if __name__ == "__main__":
    main()
