"""Recompute every published Patient Zero metric from the saved responses. Offline: no API key, no kernel clone,
no model calls, Python standard library only.

    python evaluate.py            # recompute, print the tables, write data/eval/ and docs/eval/
    python evaluate.py --check    # recompute and fail if anything differs from the committed data/eval/metrics.json

Inputs (all in this repository):
  data/cases.json, data/regz_cases.json, data/release_cases.json   the scheduled cases of the three experiments
  data/runs/<case>/<arm>-chrono-high.json                            every Savant response, with request hash and usage
  data/blame.json                                                    git-blame baselines (experiment 1)
  data/evidence/                                                     frozen by prepare_evidence.py from the kernel clone

Scoring rules
  * A method's answer is its ranked list of commit ids. Ids are mapped back to commits with the case's seeded id map.
  * hit@k: the culprit is among the first k ids. Experiment 1 culprit = the fix's Fixes: target(s); experiments 2 and 3
    culprit = the commit the kernel regression tracker (regzbot) recorded after bisection.
  * Decoys (experiment 1): the culprit is older than the history shown; the right answer is to abstain.
  * A request that failed (meta.error, empty content, unparseable JSON) or was never saved counts as a miss in the
    "scheduled" figures and is excluded from the "completed" figures. Nothing is dropped silently.
  * Memory check (fix/report only, no history): right if the returned SHA prefix (>= 7 chars) or exact subject matches.
  * Evidence availability: whether the culprit was in the history that method was given ("shown" in the run record).
  * Quote verified: every line of the first pick's quote appears in that commit as it was shown (experiments 1-2), or
    the quote contains its subject line (experiment 3). Literal "\\t" counts as a tab and "..." elision lines are skipped;
    an empty quote fails. Same rule for every method.
  * Paired comparisons use only cases where both methods completed: wins / losses / ties, an exact two-sided McNemar
    test on the discordant pairs, and a seeded paired-bootstrap 95% interval for the difference in hit@1.
  * Exclusion, decided by rule before scoring: experiment 2/3 cases whose "report" is the tracker's own housekeeping
    thread ("Thread for updating minor properties of tracked regressions").
  * Experiments 2 and 3 use the same regressions; they are separate questions about the same cases and are never pooled.
"""

import argparse
import csv
import gzip
import hashlib
import json
import math
import random
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).parent
DATA = ROOT / "data"
EV = DATA / "evidence"
OUT = DATA / "eval"
MODEL = "subq-savant-1.4"
HOUSEKEEPING = "Thread for updating minor properties of tracked regressions"

EXPERIMENTS = [
    dict(key="dir", file="regz_cases.json", title="Report to culprit, subsystem history, every commit with its diff", k=(1, 3, 5),
         arms=["whole", "bm25256k", "bm2564k", "recent64k", "fixonly", "bm25-alone"]),
    dict(key="range", file="release_cases.json", title="Report to culprit, every commit in the release range (one line each)", k=(1, 3, 5),
         arms=["whole", "bm2564k", "bm25-alone"]),
    dict(key="blind", file="blind_cases.json", title="Blind: report to culprit, search scope taken from the report, not the culprit", k=(1, 3, 5),
         arms=["whole", "iter256k", "hyb256k", "mq256k", "bm25256k", "bm2564k", "fixonly", "bm25-alone"], optional=True),
    dict(key="control", file="regz_cases.json", subset="control_cases.json", title="Negative control: full history with the recorded culprit removed", k=(1,),
         arms=["nocul"], optional=True),
    dict(key="fix", file="cases.json", title="Fix to the commit that introduced the bug (Fixes: tag hidden)", k=(1, 3),
         arms=["whole", "bm2564k", "filehist64k", "fixonly", "blame-context", "blame-bszz"]),
]
ARM_LABEL = {
    "whole": "Savant, full history (one request)",
    "bm25256k": "Savant, BM25 top 256k tokens",
    "bm2564k": "Savant, BM25 top 64k tokens",
    "iter256k": "Savant, iterative: one line per commit, then 256k of the diffs it chose (2 requests)",
    "mq256k": "Savant, multi-query BM25 fused with recency, top 256k tokens",
    "hyb256k": "Savant, hybrid BM25 + dense embeddings (bge-small), top 256k tokens",
    "nocul": "Savant, full history with the culprit removed (right answer: abstain)",
    "recent64k": "Savant, most recent 64k tokens",
    "filehist64k": "Savant, git log of the fixed files (64k)",
    "fixonly": "Savant, no history (memory check)",
    "bm25-alone": "BM25 ranking alone, no model",
    "blame-context": "git blame + neighbouring lines",
    "blame-bszz": "git blame (B-SZZ)",
}


# ---------- helpers (copied from pz/pack.py and score.py so this file stands alone) ----------
def ids_for(case):
    rng = random.Random(case["id"])
    span = range(10000, 100000) if len(case["pool"]) > 8000 else range(1000, 10000)
    nums = rng.sample(span, len(case["pool"]))
    return {sha: f"C{n}" for sha, n in zip(case["pool"], nums)}


def norm(line):
    return re.sub(r"\s+", " ", line.strip())


ELISION = re.compile(r"^[+\- ]?\s*(\.\.\.|\u2026|\[\.\.\.\])\s*$")


def split_block(block):
    """(message lines, [(file, sign, text)] diff lines) of a commit as it was shown."""
    i = block.find("\ndiff --git ")
    msg, diff = (block, "") if i < 0 else (block[:i], block[i:])
    out, f = [], None
    for ln in diff.splitlines():
        if ln.startswith("diff --git "):
            f = ln.split(" b/")[-1]
            continue
        if ln.startswith(("+++", "---", "@@", "index ", "new file", "deleted file", "similarity", "rename ", "old mode", "new mode", "[diff truncated")):
            continue
        if ln[:1] in "+- ":
            out.append((f, ln[:1], norm(ln[1:])))
    return [norm(l) for l in msg.splitlines() if norm(l)], out


def quote_v2(quote, block):
    """Scoring v2 (stricter than v1). Each quoted line is located: a line that starts with + or - must match a line
    the diff ADDS or REMOVES with that sign; any other line must match a diff line or a commit-message line.
    "code" evidence needs every line located and at least one changed line; "message" evidence means every line
    came from the commit message. Lines may come from several files. A line that is only "+" or "-" (a blank added
    or removed line) is skipped. A quote with no real line breaks but literal "\\n" separators is read both ways and
    passes if either reading passes. Returns (verified, evidence)."""
    quote = quote.replace("\\t", "\t")
    if "\n" not in quote.strip() and "\\n" in quote:
        alt = quote_v2(quote.replace("\\n", "\n"), block)
        if alt[0]:
            return alt
    lines = [l for l in quote.splitlines() if norm(l) and not ELISION.match(l) and norm(l) not in ("+", "-")]
    if not lines:
        return False, "none"
    msg, diff = split_block(block)
    msgset = set(msg)
    signed = {(sg, t) for _, sg, t in diff}
    anyline = {t for _, _, t in diff}
    changed, inmsg = 0, 0
    for l in lines:
        sg = l[:1]
        if sg in "+-" and norm(l[1:]):
            if (sg, norm(l[1:])) in signed:
                changed += 1
                continue
            return False, "none"
        t = norm(l)
        if t in anyline:
            continue
        if t in msgset:
            inmsg += 1
            continue
        return False, "none"
    if inmsg == len(lines):
        return True, "message"
    return (True, "code") if changed else (False, "none")


def quote_ok(quote, block):
    """Every quoted line must appear in the commit as shown. Literal "\\t" is read as a tab and a line that is only an
    elision mark ("...") is skipped; nothing else is relaxed. An empty quote fails."""
    hay = {norm(l) for l in block.splitlines()}
    hay_nosign = {h[1:].strip() for h in hay if h[:1] in "+- "}
    quote = quote.replace("\\t", "\t")
    lines = [norm(l) for l in quote.splitlines() if norm(l) and not ELISION.match(l)]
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


def wilson(k, n, z=1.96):
    if not n:
        return [0.0, 0.0]
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(max(0, c - h), 3), round(min(1, c + h), 3)]


def mcnemar_exact(b, c):
    n = b + c
    if not n:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(0, min(b, c) + 1)) / 2 ** n
    return round(min(1.0, 2 * tail), 4)


def boot_diff(a, b, reps=10000, seed=20261218):
    rng = random.Random(seed)
    n = len(a)
    if not n:
        return [0.0, 0.0]
    diffs = []
    for _ in range(reps):
        idx = [rng.randrange(n) for _ in range(n)]
        diffs.append(sum(a[i] - b[i] for i in idx) / n)
    diffs.sort()
    return [round(diffs[int(0.025 * reps)], 3), round(diffs[int(0.975 * reps) - 1], 3)]


def median(xs):
    return round(statistics.median(xs), 1) if xs else None


def mean(xs):
    return round(sum(xs) / len(xs), 1) if xs else None


# ---------- loading ----------
def load_blocks():
    out = {}
    with gzip.open(EV / "blocks.jsonl.gz", "rt", encoding="utf8") as f:
        for line in f:
            r = json.loads(line)
            out[r["key"]] = r["text"]
    return out


def run_file(case_id, arm):
    return DATA / "runs" / case_id / f"{arm}-chrono-high.json"


def score_run(exp, case, arm, idmap, rev, blocks, truth):
    f = run_file(case["id"], arm)
    base = dict(experiment=exp["key"], case=case["id"], arm=arm, model=MODEL, effort="high", calls=1)
    truth_set = set(case["truth"])
    if not f.exists():
        return dict(base, status="missing", hit1=False, hit3=False, hit5=False, abstain=False)
    rec = json.loads(f.read_text("utf8"))
    meta = rec.get("meta") or {}
    base.update(request_sha256=meta.get("request_sha256"), prompt_tokens=meta.get("prompt_tokens"), completion_tokens=meta.get("completion_tokens"),
                reasoning_tokens=meta.get("reasoning_tokens"), seconds=meta.get("seconds"), finish_reason=meta.get("finish_reason"),
                n_commits=rec.get("n_commits"), est_tokens=rec.get("est_tokens"), started=meta.get("started"))
    if arm == "iter256k":
        sf = run_file(case["id"], "scan")
        srec = json.loads(sf.read_text("utf8")) if sf.exists() else {}
        sm = srec.get("meta") or {}
        base.update(calls=2, scan_tokens=sm.get("prompt_tokens"), prompt_tokens=(base["prompt_tokens"] or 0) + (sm.get("prompt_tokens") or 0),
                    seconds=round((base["seconds"] or 0) + (sm.get("seconds") or 0), 1), scan_sha256=sm.get("request_sha256"))
    shown = set(rec.get("shown") or [])
    base["truth_in_input"] = (arm not in ("fixonly", "nocul")) and bool({idmap[t] for t in truth_set if t in idmap} & shown)
    if meta.get("error") or not rec.get("content"):
        return dict(base, status="error", error=str(meta.get("error") or "empty response")[:200], hit1=False, hit3=False, hit5=False, abstain=False)
    ans = parse(rec["content"])
    if ans is None:
        return dict(base, status="unparsed", hit1=False, hit3=False, hit5=False, abstain=False)
    if arm == "fixonly":
        sha = (ans.get("sha") or "").lower().strip()
        subj = norm(ans.get("subject") or "").lower()
        subjects = {norm(t["subject"]).lower() for t in truth[case["id"]]}
        hit = (len(sha) >= 7 and any(t.startswith(sha) for t in truth_set)) or bool(subj and subj in subjects)
        if case.get("decoy"):
            hit = bool(ans.get("abstain"))
        return dict(base, status="ok", hit1=hit, hit3=hit, hit5=hit, abstain=bool(ans.get("abstain")), picks=[sha] if sha else [], quote_verified=None, invented=0)
    cands = ans.get("candidates") or []
    ids = [str(c.get("id", "")).strip() for c in cands]
    picks = [rev.get(i) for i in ids]
    abstain = bool(ans.get("abstain")) or not cands
    if arm == "nocul":  # the culprit is not in the input: the right answer is to abstain
        conf = cands[0].get("confidence") if cands else None
        return dict(base, status="ok", hit1=abstain, hit3=abstain, hit5=abstain, abstain=abstain, confidence=conf,
                    confident_wrong=(not abstain) and conf is not None and conf >= 0.7, picks=[x for x in picks if x][:3], invented=sum(1 for i in ids if i not in shown))
    qv, q2, ev = None, None, None
    if cands and picks[0]:
        blk = blocks.get(f"{case['id']}|{picks[0]}")
        if blk is not None:
            q = cands[0].get("quote", "")
            qv = (bool(norm(q)) and norm(q) in norm(blk)) if exp["key"] == "range" else quote_ok(q, blk)
            q2, ev = (qv, "subject" if qv else "none") if exp["key"] == "range" else quote_v2(q, blk)
    hits = [any(p in truth_set for p in picks[:k]) for k in (1, 3, 5)]
    if case.get("decoy"):
        hits = [abstain] * 3
    return dict(base, status="ok", hit1=hits[0], hit3=hits[1], hit5=hits[2], abstain=abstain, picks=[p or ("invented:" + i) for p, i in zip(picks, ids)],
                quote_verified=qv, quote_v2=q2, evidence=ev, joint1=bool(hits[0] and q2), joint1_v1=bool(hits[0] and qv), invented=sum(1 for i in ids if i not in shown), confidence=cands[0].get("confidence") if cands else None)


def score_offline(exp, case, arm, bm25, blame):
    base = dict(experiment=exp["key"], case=case["id"], arm=arm, model=None, calls=0, prompt_tokens=0, seconds=0, status="no-model")
    truth_set = set(case["truth"])
    if arm == "bm25-alone":
        top = bm25[case["id"]]["top"]
        hits = [any(p in truth_set for p in top[:k]) for k in (1, 3, 5)]
        return dict(base, hit1=hits[0], hit3=hits[1], hit5=hits[2], abstain=False, picks=top[:5], truth_rank=bm25[case["id"]]["truth_rank"], truth_in_input=True)
    mode = arm.split("-", 1)[1]
    ranked = blame[case["id"]][mode]
    in_pool = [s for s in ranked[:3] if s in set(case["pool"])]
    if case.get("decoy"):
        h = not in_pool
        return dict(base, hit1=h, hit3=h, hit5=h, abstain=not ranked, picks=ranked[:3])
    return dict(base, hit1=bool(ranked) and ranked[0] in truth_set, hit3=bool(truth_set & set(ranked[:3])), hit5=bool(truth_set & set(ranked[:3])),
                abstain=not ranked, picks=ranked[:3])


def paraphrases(case, subject):
    """The report contains 75% or more of the words of the culprit subject (after its "prefix: ")."""
    tail = subject.lower().split(": ")[-1]
    words = re.findall(r"[a-z0-9_]{3,}", tail)
    have = set(re.findall(r"[a-z0-9_]{3,}", (case.get("report_subject", "") + " " + case.get("report", "")).lower()))
    return len(words) >= 4 and sum(w in have for w in words) / len(words) >= 0.75


def size_band(n):
    return "history under 500 commits" if n < 500 else "history 500-1,499 commits" if n < 1500 else "history 1,500+ commits"


def calibration(rows, arms):
    """Answer only when the top pick's stated confidence is at least t: coverage = answered / scheduled,
    accuracy = right first / answered. Abstentions and failures never count as answered."""
    out = {}
    for arm in arms:
        rs = [r for r in rows if r["arm"] == arm]
        if not rs or not any(r.get("confidence") is not None for r in rs):
            continue
        pts = []
        for t in (0, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95):
            ans = [r for r in rs if r["status"] == "ok" and not r.get("abstain") and r.get("confidence") is not None and r["confidence"] >= t]
            ok = sum(bool(r["hit1"]) for r in ans)
            pts.append(dict(t=t, answered=len(ans), right=ok, coverage=round(len(ans) / len(rs), 3), accuracy=round(ok / len(ans), 3) if ans else None))
        out[arm] = pts
    return out


def strata_for(exp, case, leak, search_row):
    if exp["key"] == "fix":
        return ["decoys"] if case.get("decoy") else ["all", case["fix_kind"]]
    if exp["key"] == "control":
        return ["all"]
    out = ["all", "bisect mentioned" if case.get("bisect_mentioned") else "no bisect mentioned"]
    if leak and leak.get("quotes_culprit_code"):
        out.append("report quotes culprit code")
    else:
        out.append("report does not quote culprit code")
    if exp["key"] == "range":
        out.append("merge window" if len(case["pool"]) > 3000 else "rc to rc")
    else:
        out.append(size_band(len(case["pool"])))
    if exp["key"] == "blind":
        out.append("culprit inside the blind history" if case["truth"][0] in set(case["pool"]) else "culprit outside the blind history")
        out.append("scoped by subject prefix" if case["scope_rule"]["rule"] == "A" else "scoped by mailing list")
    if not case.get("bisect_mentioned") and not (leak and leak.get("quotes_culprit_code")):
        out.append("no bisect mentioned and no culprit code quoted")
    if paraphrases(case, case.get("truth_subject") or ""):
        out.append("report paraphrases the culprit subject")
    if search_row is not None and search_row.get("status") == "ok":
        out.append("BM25-64k input had the culprit" if search_row.get("truth_in_input") else "BM25-64k input missed the culprit")
    return out


def summarize(rows, arms, ks):
    out = []
    for arm in arms:
        rs = [r for r in rows if r["arm"] == arm]
        if not rs:
            continue
        n = len(rs)
        done = [r for r in rs if r["status"] in ("ok", "no-model")]
        model = [r for r in done if r.get("calls")]
        s = dict(arm=arm, label=ARM_LABEL[arm], scheduled=n, completed=len(done), failed=n - len(done),
                 failures=sorted({r["status"] + (": " + r.get("error", "")[:60] if r.get("error") else "") for r in rs if r["status"] not in ("ok", "no-model")}),
                 abstain=sum(bool(r.get("abstain")) for r in done),
                 truth_in_input=sum(bool(r.get("truth_in_input")) for r in rs),
                 truth_missing_answered=sum(1 for r in done if r.get("calls") and r["arm"] != "fixonly" and not r.get("truth_in_input")),
                 quote_verified=sum(r.get("quote_verified") is True for r in done),
                 quote_checked=sum(r.get("quote_verified") is not None for r in done),
                 quote_v2_verified=sum(r.get("quote_v2") is True for r in done),
                 evidence_code=sum(r.get("evidence") == "code" for r in done),
                 evidence_message=sum(r.get("evidence") == "message" for r in done),
                 joint1=sum(bool(r.get("joint1")) for r in rs),
                 joint1_v1=sum(bool(r.get("joint1_v1")) for r in rs),
                 joint1_ci95=wilson(sum(bool(r.get("joint1")) for r in rs), n),
                 hit1_unverified=sum(1 for r in done if r["hit1"] and r.get("quote_v2") is False),
                 no_evidence_answered=sum(1 for r in done if r.get("calls") and r["arm"] not in ("fixonly",) and not r.get("truth_in_input")),
                 no_evidence_abstained=sum(1 for r in done if r.get("calls") and r["arm"] not in ("fixonly",) and not r.get("truth_in_input") and r.get("abstain")),
                 no_evidence_confident=sum(1 for r in done if r.get("calls") and r["arm"] not in ("fixonly",) and not r.get("truth_in_input") and not r.get("abstain") and (r.get("confidence") or 0) >= 0.7),
                 no_evidence_conf90=sum(1 for r in done if r.get("calls") and r["arm"] not in ("fixonly",) and not r.get("truth_in_input") and not r.get("abstain") and (r.get("confidence") or 0) >= 0.9),
                 invented_ids=sum(r.get("invented") or 0 for r in done),
                 calls_per_case=1 if model else 0,
                 mean_input_tokens=mean([r["prompt_tokens"] for r in model if r.get("prompt_tokens")]),
                 median_input_tokens=median([r["prompt_tokens"] for r in model if r.get("prompt_tokens")]),
                 max_input_tokens=max([r["prompt_tokens"] for r in model if r.get("prompt_tokens")], default=None),
                 mean_seconds=mean([r["seconds"] for r in model if r.get("seconds")]),
                 median_seconds=median([r["seconds"] for r in model if r.get("seconds")]))
        for k in ks:
            hk = sum(bool(r[f"hit{k}"]) for r in rs)
            s[f"hit{k}"] = hk
            s[f"hit{k}_rate"] = round(hk / n, 3)
            s[f"hit{k}_ci95"] = wilson(hk, n)
            s[f"hit{k}_of_completed"] = sum(bool(r[f"hit{k}"]) for r in done)
        out.append(s)
    return out


def paired(rows, a, b, ks):
    ra = {r["case"]: r for r in rows if r["arm"] == a and r["status"] in ("ok", "no-model")}
    rb = {r["case"]: r for r in rows if r["arm"] == b and r["status"] in ("ok", "no-model")}
    common = sorted(set(ra) & set(rb))
    out = dict(a=a, b=b, n=len(common))
    for k in list(ks) + ["joint1"]:
        key = k if k == "joint1" else f"hit{k}"
        if k == "joint1" and not any("joint1" in ra[c] for c in common):
            continue
        x = [int(bool(ra[c].get(key))) for c in common]
        y = [int(bool(rb[c].get(key))) for c in common]
        win = sum(1 for i, j in zip(x, y) if i and not j)
        loss = sum(1 for i, j in zip(x, y) if j and not i)
        out[key] = dict(a=sum(x), b=sum(y), wins=win, losses=loss, ties=len(common) - win - loss,
                              mcnemar_p=mcnemar_exact(win, loss), diff=round((sum(x) - sum(y)) / len(common), 3) if common else 0,
                              diff_ci95=boot_diff(x, y))
    return out


def evaluate():
    blocks = load_blocks()
    truth = json.loads((EV / "truth.json").read_text("utf8"))
    bm25 = json.loads((EV / "bm25_alone.json").read_text("utf8"))
    leaks = json.loads((EV / "leak_audit.json").read_text("utf8"))
    blame = json.loads((DATA / "blame.json").read_text("utf8"))
    trunc = json.loads((EV / "truncation.json").read_text("utf8")) if (EV / "truncation.json").exists() else {}
    fixc = json.loads((EV / "fix_confirmation.json").read_text("utf8")) if (EV / "fix_confirmation.json").exists() else {}
    manifest, metrics = [], dict(scoring=dict(
        version=2,
        hit="a pick is right when its SHA is the culprit regzbot recorded; failures count as misses in 'scheduled' rates",
        quote_v1="every quoted line appears somewhere in the picked commit as shown (literal \\t = tab, '...' lines skipped); kept for comparison",
        quote_v2="lines quoted with + or - must be lines that commit adds or removes, with that sign; other lines must be diff context or commit-message lines; at least one changed line for 'code' evidence; blank sign-only lines skipped; literal \\n separators read as line breaks if that verifies",
        joint1="right first AND the top pick's quote verifies under v2 (joint1_v1 uses v1)",
        changes="v1 (published 2026-12-18, metrics hash c150c85904ff33c9) had no v2 quotes, joint metric, size, paraphrase, truncation or calibration fields; hit counts are unchanged"),
        model=MODEL, request=dict(reasoning_effort="high", max_tokens=48000, temperature="fixed by the API at 1",
                                                           response_format="json_schema"), experiments={})
    for exp in EXPERIMENTS:
        if exp.get("optional") and not (DATA / exp["file"]).exists():
            continue
        cases = json.loads((DATA / exp["file"]).read_text("utf8"))["cases"]
        if exp.get("subset"):
            if not (DATA / exp["subset"]).exists():
                continue
            keep = json.loads((DATA / exp["subset"]).read_text("utf8"))["cases"]
            cases = [c for c in cases if c["id"] in set(keep)]
        if exp["key"] == "blind" and not any(run_file(c["id"], "whole").exists() for c in cases):
            continue
        excluded = [c["id"] for c in cases if HOUSEKEEPING in c.get("report_subject", "")]
        cases = [c for c in cases if c["id"] not in excluded]
        rows, case_strata = [], {}
        for c in cases:
            idmap = ids_for(c)
            rev = {v: k for k, v in idmap.items()}
            crow = []
            for arm in exp["arms"]:
                if arm in ("bm25-alone", "blame-context", "blame-bszz"):
                    crow.append(score_offline(exp, c, arm, bm25, blame))
                else:
                    crow.append(score_run(exp, c, arm, idmap, rev, blocks, truth))
            search = next((r for r in crow if r["arm"] == "bm2564k"), None)
            st = strata_for(exp, c, leaks.get(c["id"]), search)
            big = next((r for r in crow if r["arm"] == "bm25256k"), None)
            if big is not None and big.get("status") == "ok":
                st.append("BM25-256k input had the culprit" if big.get("truth_in_input") else "BM25-256k input missed the culprit")
            if exp["key"] in ("dir", "blind") and c["id"] in fixc:
                st.append("maintainers' fix also names the culprit" if fixc[c["id"]]["confirmed_by"] else "only the tracker names the culprit")
            if exp["key"] == "dir" and c["id"] in trunc:
                st.append("culprit diff truncated" if trunc[c["id"]]["culprit_truncated"] else "culprit diff complete")
            if not c.get("decoy") and all(r["status"] in ("ok", "no-model") for r in crow):
                st.append("every method answered")
            for r in crow:
                r["strata"] = st
                r["truth"] = c["truth"]
                r["pool_size"] = len(c["pool"])
            rows += crow
            case_strata[c["id"]] = st
        names = sorted({s for st in case_strata.values() for s in st}, key=lambda s: (s != "all", s))
        e = dict(title=exp["title"], scheduled_cases=len(cases), excluded=excluded, strata={})
        for s in names:
            rs = [r for r in rows if s in r["strata"]]
            arms = [a for a in exp["arms"] if any(r["arm"] == a for r in rs)]
            e["strata"][s] = dict(
                cases=len({r["case"] for r in rs}),
                arms=summarize(rs, arms, exp["k"]),
                paired=[paired(rs, "whole", b, exp["k"]) for b in arms if b != "whole" and "whole" in arms],
            )
        e["calibration"] = calibration([r for r in rows if "all" in r["strata"]], exp["arms"])
        if exp["key"] == "dir" and trunc:
            tc = [trunc[c["id"]] for c in cases if c["id"] in trunc]
            e["truncation"] = dict(
                rule="each commit's diff is cut at 24,000 characters (pz/pack.py MAX_COMMIT_CHARS); the cut is marked in the prompt",
                cases=len(tc), cases_with_a_cut=sum(1 for t in tc if t["pool_truncated"]),
                pool_commits=sum(t["pool"] for t in tc), pool_commits_cut=sum(t["pool_truncated"] for t in tc),
                culprits_cut=sorted(c["id"] for c in cases if trunc.get(c["id"], {}).get("culprit_truncated")),
                shown={a: dict(shown=sum(t["arms"].get(a, {}).get("shown", 0) for t in tc), cut=sum(t["arms"].get(a, {}).get("truncated", 0) for t in tc))
                       for a in ("whole", "bm25256k", "bm2564k", "recent64k")})
        metrics["experiments"][exp["key"]] = e
        manifest += rows
    return metrics, manifest


def print_tables(metrics):
    for key, e in metrics["experiments"].items():
        print(f"\n=== {key}: {e['title']} ({e['scheduled_cases']} cases; excluded {e['excluded'] or 'none'})")
        for s, d in e["strata"].items():
            if s not in ("all", "decoys", "merge window", "BM25-64k input missed the culprit", "bisect mentioned", "no bisect mentioned"):
                continue
            print(f"  -- {s} ({d['cases']} cases)")
            for a in d["arms"]:
                k3 = f" top3 {a['hit3']:>3}" if "hit3" in a else ""
                k5 = f" top5 {a['hit5']:>3}" if "hit5" in a else ""
                print(f"    {a['arm']:13} sched {a['scheduled']:>3} done {a['completed']:>3} | top1 {a['hit1']:>3} {a['hit1_ci95']}{k3}{k5} | abst {a['abstain']:>2} | in-input {a['truth_in_input']:>3} | quote {a['quote_verified']}/{a['quote_checked']} | tok {a['mean_input_tokens']} | s {a['mean_seconds']}")
            for p in d["paired"]:
                h = p["hit1"]
                print(f"    whole vs {p['b']:12} n={p['n']:>3} top1 {h['a']}-{h['b']}  W/L/T {h['wins']}/{h['losses']}/{h['ties']}  McNemar p={h['mcnemar_p']}  diff {h['diff']} CI {h['diff_ci95']}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="fail if the recomputed metrics differ from data/eval/metrics.json")
    args = ap.parse_args()
    metrics, manifest = evaluate()
    blob = json.dumps(metrics, indent=1, sort_keys=True)
    if args.check:
        old = (OUT / "metrics.json").read_text("utf8") if (OUT / "metrics.json").exists() else ""
        if old != blob:
            print("MISMATCH: recomputed metrics differ from data/eval/metrics.json")
            sys.exit(1)
        print("OK: metrics.json reproduced exactly from the saved responses", hashlib.sha256(blob.encode()).hexdigest()[:16])
        return
    print_tables(metrics)
    for d in (OUT, ROOT / "docs" / "eval"):
        d.mkdir(parents=True, exist_ok=True)
        (d / "metrics.json").write_text(blob, "utf8")
        (d / "manifest.json").write_text(json.dumps(manifest, indent=0, sort_keys=True), "utf8")
        cols = ["experiment", "case", "arm", "status", "hit1", "hit3", "hit5", "abstain", "truth_in_input", "quote_verified", "quote_v2", "evidence", "joint1", "confidence", "invented",
                "prompt_tokens", "completion_tokens", "seconds", "calls", "pool_size", "n_commits", "request_sha256", "model", "truth", "picks", "strata", "error"]
        with open(d / "manifest.csv", "w", newline="", encoding="utf8") as f:
            w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            for r in manifest:
                w.writerow({k: (";".join(map(str, r[k])) if isinstance(r.get(k), list) else r.get(k)) for k in cols})
    print("\nwrote data/eval/ and docs/eval/ (metrics.json, manifest.json, manifest.csv);", len(manifest), "case-method rows")


if __name__ == "__main__":
    main()
