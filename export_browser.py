"""Export the case browser data for docs/ from the saved runs and data/eval/manifest.json. No model calls.

python export_browser.py

Writes docs/data/index.json (every case of experiments 2 and 3, with each method's verdict) and
docs/data/case/<id>.json (the report, the candidate pool, what each method was given, its answer and the scoring).
Needs the local commit caches (data/commits, data/ranges) for commit subjects and dates.
"""

import json
import re
from pathlib import Path

from pz import pack
from score import parse

ROOT = Path(__file__).parent
DATA = ROOT / "data"
OUT = ROOT / "docs" / "data"
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
KORG = "https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/commit/?id="
EXPS = {"dir": ("regz_cases.json", ["whole", "bm25256k", "bm2564k", "recent64k", "fixonly", "bm25-alone"]),
        "range": ("release_cases.json", ["whole", "bm2564k", "bm25-alone"]),
        "blind": ("blind_cases.json", ["whole", "iter256k", "hyb256k", "mq256k", "bm25256k", "bm2564k", "fixonly", "bm25-alone"])}


def redact(t):
    return EMAIL.sub("[email]", t or "")


HEX = re.compile(r"\b[0-9a-f]{7,40}\b", re.I)


def blind(t, truth_shas):
    """Pre-reveal text: e-mail addresses removed and any hex string that is a prefix of the culprit's SHA masked."""
    t = redact(t)
    return HEX.sub(lambda m: "[commit]" if any(s.lower().startswith(m.group(0).lower()) for s in truth_shas) else m.group(0), t)


def head(block, kind):
    """(date, subject, files) of a commit as it was shown."""
    if kind == "range":
        parts = [p.strip() for p in block.split(" | ")]
        return parts[1], parts[2], parts[3]
    lines = block.splitlines()
    date = re.search(r"Date: (\S+)", block).group(1)
    body = [l for l in lines[2:] if l.strip()]
    subj = body[0] if body else ""
    files = sorted({m.group(1) for m in re.finditer(r"^diff --git a/(\S+)", block, re.M)})
    return date, subj, ", ".join(files[:4]) + (f" (+{len(files) - 4})" if len(files) > 4 else "")


def runs(cid, arm):
    f = DATA / "runs" / cid / f"{arm}-chrono-high.json"
    return json.loads(f.read_text("utf8")) if f.exists() else None


def spans(idx):
    """Sorted indices -> [[start, length], ...]."""
    out = []
    for i in sorted(idx):
        if out and out[-1][0] + out[-1][1] == i:
            out[-1][1] += 1
        else:
            out.append([i, 1])
    return out


def main():
    manifest = json.loads((DATA / "eval" / "manifest.json").read_text("utf8"))
    rows = {(r["experiment"], r["case"], r["arm"]): r for r in manifest}
    bm25 = json.loads((DATA / "evidence" / "bm25_alone.json").read_text("utf8"))
    leaks = json.loads((DATA / "evidence" / "leak_audit.json").read_text("utf8"))
    fixc = json.loads((DATA / "evidence" / "fix_confirmation.json").read_text("utf8"))
    (OUT / "case").mkdir(parents=True, exist_ok=True)
    index = []
    metrics = json.loads((DATA / "eval" / "metrics.json").read_text("utf8"))
    for exp, (fname, arms) in EXPS.items():
        if not (DATA / fname).exists() or exp not in metrics["experiments"]:
            continue
        allarms = metrics["experiments"][exp]["strata"]["all"]["arms"]
        best = max((a for a in allarms if a["arm"] not in ("whole", "fixonly", "bm25-alone") and a.get("calls_per_case")), key=lambda a: a["hit1"])["arm"]
        cases = [c for c in json.loads((DATA / fname).read_text("utf8"))["cases"] if (exp, c["id"], "whole") in rows]
        for c in cases:
            idmap, blk = pack.blocks(c)
            pos = {s: i for i, s in enumerate(c["pool"])}
            rev = {v: k for k, v in idmap.items()}
            meta = {s: head(blk[s], exp) for s in c["pool"]}
            t = c["truth"][0]

            def commit(s):
                if s not in meta:  # the culprit can lie outside a blind history
                    from pz import gitx
                    mm = gitx.meta(s)
                    return dict(i=None, id=None, sha=s[:12], date=mm["date"][:10], subject=redact(mm["subject"]), files=[], url=KORG + s, outside=True)
                d, subj, files = meta[s]
                return dict(i=pos[s], id=idmap[s], sha=s[:12], date=d, subject=redact(subj), files=files, url=KORG + s)

            methods = {}
            for arm in arms:
                r = rows.get((exp, c["id"], arm))
                if not r:
                    continue
                m = dict(status=r["status"], hit1=r["hit1"], hit3=r["hit3"], hit5=r.get("hit5"), abstain=r.get("abstain"),
                         truth_in_input=r.get("truth_in_input"), tokens=r.get("prompt_tokens"), seconds=r.get("seconds"),
                         sha256=r.get("request_sha256"), error=r.get("error"), joint1=r.get("joint1"))
                if arm == "bm25-alone":
                    m["picks"] = [dict(commit(s), rank=k + 1) for k, s in enumerate(bm25[c["id"]]["top"][:5])]
                    m["truth_rank"] = bm25[c["id"]]["truth_rank"]
                    m["seen"] = "all"
                elif arm == "fixonly":
                    rec = runs(c["id"], arm)
                    ans = parse(rec.get("content") or "") or {}
                    m["picks"] = []
                    m["said"] = redact((ans.get("subject") or ans.get("reason") or "")[:300])
                    m["seen"] = "none"
                else:
                    rec = runs(c["id"], arm)
                    ans = parse((rec or {}).get("content") or "") or {}
                    shown = [rev[i] for i in (rec or {}).get("shown") or [] if i in rev]
                    m["seen"] = "all" if arm == "whole" else spans(pos[s] for s in shown)
                    m["seen_n"] = len(shown)
                    m["summary"] = redact(ans.get("bug_summary") or "")
                    picks = []
                    for k, cand in enumerate((ans.get("candidates") or [])[:5]):
                        s = rev.get(str(cand.get("id", "")).strip())
                        p = commit(s) if s else dict(id=str(cand.get("id")), invented=True)
                        p.update(rank=k + 1, confidence=cand.get("confidence"), quote=redact(cand.get("quote") or "")[:1500],
                                 reason=redact(cand.get("reason") or "")[:1200])
                        if k == 0:
                            p["quote_ok"] = r.get("quote_v2")
                            p["quote_v1"] = r.get("quote_verified")
                            p["evidence"] = r.get("evidence")
                        picks.append(p)
                    m["picks"] = picks
                methods[arm] = m
            strongest = best if best in methods else "bm2564k"
            w, b = methods.get("whole", {}), methods.get(strongest, {})
            if w.get("status") != "ok" or b.get("status") != "ok":
                outcome = "incomplete"
            else:
                outcome = {(True, True): "both", (True, False): "full", (False, True): "retrieval", (False, False): "neither"}[(bool(w["hit1"]), bool(b["hit1"]))]
            dates = [meta[s][0] for s in c["pool"]]
            lk = leaks.get(c["id"], {})
            detail = dict(
                id=c["id"], exp=exp, title=blind(c["report_subject"], c["truth"]), report_subject=blind(c["report_subject"], c["truth"]),
                report=blind(c["report"], c["truth"])[:12000], report_url=c.get("report_url"), report_date=c["report_date"][:10],
                scope=c.get("path") if exp in ("dir", "blind") else f"{c['good']}..{c['bad']}", good=c.get("good"), bad=c.get("bad"),
                n=len(c["pool"]), first=dates[0], last=dates[-1], ticks=[[i, dates[i]] for i in range(0, len(dates), max(1, len(dates) // 8))],
                truth=commit(t), bisect=bool(c.get("bisect_mentioned")), quotes_code=lk.get("quotes_culprit_code", 0),
                outcome=outcome, outcome_vs=strongest, methods=methods, confirm=fixc.get(c["id"]),
            )
            if exp == "blind":
                detail["scope_rule"] = c["scope_rule"]
                detail["window_start"] = c["window_start"]
                detail["truth_in_pool"] = t in pos
            if exp in ("dir", "blind"):
                detail["truth_diff"] = (blk[t] if t in blk else pack.commit_block(t, "outside", [c["path"]]))[:40000]
            if exp == "dir" or (exp == "blind" and t in pos):
                lineup = []
                for a in ("whole", "bm25256k", "bm2564k", "recent64k", "bm25-alone"):
                    for pk in methods.get(a, {}).get("picks", [])[:1 if a != "bm25-alone" else 5]:
                        if pk.get("sha") and pk["sha"] not in lineup and len(lineup) < 3:
                            lineup.append(pk["sha"])
                if t[:12] not in lineup:
                    lineup.append(t[:12])
                for pk in methods.get("bm25-alone", {}).get("picks", []):
                    if len(lineup) >= 4:
                        break
                    if pk["sha"] not in lineup:
                        lineup.append(pk["sha"])
                full = {x[:12]: x for x in c["pool"]}
                detail["lineup"] = sorted(pos[full[x]] for x in lineup)
            if exp in ("dir", "blind"):
                detail["pool"] = [[meta[s][0], redact(meta[s][1])] for s in c["pool"]]
            (OUT / "case" / f"{c['id']}.json").write_text(json.dumps(detail, separators=(",", ":")), "utf8")
            index.append(dict(id=c["id"], exp=exp, title=detail["title"], scope=detail["scope"], n=detail["n"], date=detail["report_date"],
                              bisect=detail["bisect"], quotes_code=detail["quotes_code"], outcome=outcome,
                              tokens=w.get("tokens"), v={a: (None if m["status"] not in ("ok", "no-model") else (1 if m["hit1"] else 3 if m.get("hit3") else 5 if m.get("hit5") else 0))
                                                          for a, m in methods.items()},
                              inp={a: m.get("truth_in_input") for a, m in methods.items()}))
        print(exp, len(cases))
    (OUT / "index.json").write_text(json.dumps(index, separators=(",", ":")), "utf8")
    sizes = sorted((p.stat().st_size, p.name) for p in (OUT / "case").glob("*.json"))
    print("cases", len(index), "largest", sizes[-3:], "total", sum(s for s, _ in sizes))


if __name__ == "__main__":
    main()
