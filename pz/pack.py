"""Turn a case into prompts for each arm. IDs are random per case, so an ID carries no date or order."""

import hashlib
import json
import math
import random
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

import tiktoken

from . import gitx

ENC = tiktoken.get_encoding("cl100k_base")
CACHE = Path(__file__).resolve().parent.parent / "data" / "commits"
MAX_COMMIT_CHARS = 24000


def ntok(text):
    return len(ENC.encode(text, disallowed_special=()))


def ids_for(case):
    rng = random.Random(case["id"])
    span = range(10000, 100000) if len(case["pool"]) > 8000 else range(1000, 10000)
    nums = rng.sample(span, len(case["pool"]))
    return {sha: f"C{n}" for sha, n in zip(case["pool"], nums)}


_MEMO = {}


def commit_block(sha, cid, paths):
    mk = (sha, tuple(paths))
    if mk in _MEMO:
        return f"<commit id=\"{cid}\">\n{_MEMO[mk]}\n</commit id=\"{cid}\">\n"
    CACHE.mkdir(parents=True, exist_ok=True)
    key = CACHE / f"{sha}-{hashlib.sha1('|'.join(paths).encode()).hexdigest()[:8]}.txt"
    if key.exists():
        body = key.read_text("utf8")
    else:
        m = gitx.meta(sha)
        msg = gitx.clean_message(gitx.message(sha))
        diff = gitx.patch(sha, paths, MAX_COMMIT_CHARS)
        body = f"Date: {m['date'][:10]}  Author: {m['author']}\n{msg}\n\n{diff}"
        key.write_text(body, "utf8")
    _MEMO[mk] = body
    return f"<commit id=\"{cid}\">\n{body}\n</commit id=\"{cid}\">\n"


def fix_block(case):
    if case.get("kind") in ("report", "range"):
        return f"<report>\nDate: {case['report_date'][:10]}\nSubject: {case['report_subject']}\n\n{case['report']}\n</report>\n"
    m = gitx.meta(case["fix"])
    msg = gitx.clean_message(gitx.message(case["fix"]))
    diff = gitx.patch(case["fix"], [], 60000)
    return f"<fix>\nDate: {m['date'][:10]}\n{msg}\n\n{diff}\n</fix>\n"


def scope_paths(case):
    base = case["path"].rstrip("/") + "/"
    return sorted({case["path"], *(f for f in case["fix_files"] if not f.startswith(base))})


# ---------- retrieval ----------
WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]{2,}")


def terms(text):
    out = []
    for w in WORD.findall(text):
        lw = w.lower()
        out.append(lw)
        if "_" in lw:
            out.extend(p for p in lw.split("_") if len(p) > 2)
    return out


def bm25_rank(query, docs, k1=1.4, b=0.75):
    toks = [terms(d) for d in docs]
    n = len(docs)
    avg = sum(len(t) for t in toks) / max(n, 1)
    df = Counter()
    for t in toks:
        df.update(set(t))
    q = Counter(terms(query))
    scores = []
    for i, t in enumerate(toks):
        tf = Counter(t)
        L = len(t)
        s = 0.0
        for w, qn in q.items():
            if w not in tf:
                continue
            idf = math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5))
            s += idf * tf[w] * (k1 + 1) / (tf[w] + k1 * (1 - b + b * L / avg))
        scores.append(s)
    return sorted(range(n), key=lambda i: -scores[i])


# ---------- arms ----------
_RANGES = {}


def range_line(rec, cid):
    files = rec["files"]
    shown = ", ".join(files[:6]) + (f" (+{len(files) - 6} more)" if len(files) > 6 else "")
    return f"{cid} | {rec['date']} | {rec['subject']} | {shown} | {rec['summary']}\n"


def blocks(case):
    if case.get("kind") == "range":
        key = f"{case['good']}..{case['bad']}"
        if key not in _RANGES:
            recs = json.loads((CACHE.parent / "ranges" / f"{key}.json").read_text("utf8"))
            _RANGES[key] = {r["sha"]: r for r in recs}
        idmap = ids_for(case)
        recs = _RANGES[key]
        return idmap, {sha: range_line(recs[sha], idmap[sha]) for sha in case["pool"]}
    idmap = ids_for(case)
    paths = scope_paths(case)
    return idmap, {sha: commit_block(sha, idmap[sha], paths) for sha in case["pool"]}


LOGLINE = re.compile(r"(\[\s*\d+\.\d+\]|warning|error|fail|bug:|oops|call trace|rip:|timeout|stall|hang|panic|-\d+\b)", re.I)
IDENT = re.compile(r"\b([A-Za-z_]\w*_\w+|\w+\(\)|CONFIG_\w+|[A-Z][a-z]+[A-Z]\w+|[0-9a-f]{4}:[0-9a-f]{4})")


def report_queries(case):
    """Four views of the report for multi-query retrieval: all of it, its subject, its identifiers, its log lines."""
    rep = case.get("report", "")
    logs = "\n".join(l for l in rep.splitlines() if LOGLINE.search(l))
    idents = " ".join(IDENT.findall(case.get("report_subject", "") + "\n" + rep))
    qs = [fix_block(case), case.get("report_subject", ""), idents, logs]
    return [q for q in qs if q.strip()]


def rrf(rankings, k=60):
    score = Counter()
    for r in rankings:
        for pos, x in enumerate(r):
            score[x] += 1.0 / (k + pos + 1)
    return sorted(score, key=lambda x: -score[x])


def header(block):
    """id | date | subject | files, from a commit block as shown in the full-history prompt."""
    lines = block.split("\n")
    cid = re.search(r'id="(C\d+)"', lines[0]).group(1)
    date = lines[1][6:16] if lines[1].startswith("Date: ") else ""
    subj = lines[2] if len(lines) > 2 else ""
    files = sorted({m.group(1) for m in re.finditer(r"^diff --git a/\S+ b/(\S+)", block, re.M)})
    return f"{cid} | {date} | {subj} | {' '.join(files)[:300]}\n"


def iter_picks(case):
    """Commit ids the model asked to open in the scan round (data/runs/<id>/scan-chrono-high.json)."""
    p = CACHE.parent / "runs" / case["id"] / "scan-chrono-high.json"
    rec = json.loads(p.read_text("utf8"))
    try:
        ans = json.loads(rec["content"])
    except Exception:
        m = re.search(r"\{.*\}", rec.get("content") or "", re.S)
        ans = json.loads(m.group(0)) if m else {}
    return [x.strip() for x in ans.get("open", []) if isinstance(x, str)]


def select(case, arm, budget, order="chrono"):
    """Return the list of pool shas shown to the model for this arm."""
    idmap, blk = blocks(case)
    pool = case["pool"]
    if arm == "whole":
        chosen = list(pool)
    elif arm == "nocul":  # negative control: the full history with the recorded culprit removed
        chosen = [x for x in pool if x not in set(case["truth"])]
    elif arm == "scan":  # one line per commit; the model chooses which diffs to open
        chosen = list(pool)
    elif arm == "fixonly":
        chosen = []
    else:
        if arm == "bm25":
            q = fix_block(case)
            ranked = [pool[i] for i in bm25_rank(q, [blk[s] for s in pool])]
        elif arm == "mq":  # multi-query BM25 fused with a recency ranking (reciprocal rank fusion)
            docs = [blk[x] for x in pool]
            ranks = [[pool[i] for i in bm25_rank(q, docs)] for q in report_queries(case)]
            ranked = rrf(ranks + [list(reversed(pool))])
        elif arm == "hyb":  # hybrid: BM25 fused with dense embedding similarity (embed_rank.py)
            docs = [blk[x] for x in pool]
            dense = json.loads((CACHE.parent / "embed" / f"{case['id']}.json").read_text("utf8"))["ranked"]
            ranked = rrf([[pool[i] for i in bm25_rank(fix_block(case), docs)], dense])
        elif arm == "iter":  # the commits the model chose in the scan round, in its order
            rev = {v: k for k, v in idmap.items()}
            ranked = [rev[i] for i in dict.fromkeys(iter_picks(case)) if i in rev]
        elif arm == "recent":
            ranked = list(reversed(pool))  # the latest changes first: "what changed lately?"
        elif arm == "filehist":
            fset = set(case["fix_files"])
            touched = [s for s in pool if fset & set(gitx.files(s))]
            ranked = list(reversed(touched))  # most recent first, like `git log -- file`
        else:
            raise ValueError(arm)
        chosen, used = [], 0
        for s in ranked:
            t = ntok(blk[s])
            if used + t > budget:
                continue
            chosen.append(s)
            used += t
        chosen = [s for s in pool if s in set(chosen)]  # show chronologically
    if order == "reverse":
        chosen = list(reversed(chosen))
    elif order == "shuffle":
        chosen = list(chosen)
        random.Random(case["id"] + "shuffle").shuffle(chosen)
    return chosen, idmap, blk


SYSTEM = (
    "You are an experienced Linux kernel maintainer doing root-cause archaeology. "
    "You answer only from the material provided and you say when the material does not settle the question."
)

TASK = """A kernel developer wrote the fix in <fix>. Your job is to find the earlier commit that INTRODUCED the bug this fix repairs: the commit the developer would name in a `Fixes:` tag.

{history_note}

Rules:
- Answer only with commit ids that appear in <history>. Never invent an id.
- Rank up to 3 candidates, most likely first.
- For each candidate, copy 1-6 lines verbatim from THAT commit's diff that introduced the faulty behaviour (keep the leading + or -), and explain the causal link in at most 3 sentences.
- The introducing commit is often not the last commit that touched the fixed lines. Think about when the faulty assumption, missing check, wrong ordering or broken contract first appeared.
- If no commit in <history> plausibly introduced the bug, set "abstain" to true."""

FIXONLY_TASK = """A kernel developer wrote the fix in <fix>. Which earlier upstream Linux commit introduced the bug it repairs (the commit for its `Fixes:` tag)?
You have no repository access. If you genuinely know the commit, give its 12-character SHA and exact subject line; otherwise abstain. Do not guess."""

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["candidates", "abstain", "bug_summary"],
    "properties": {
        "bug_summary": {"type": "string"},
        "abstain": {"type": "boolean"},
        "candidates": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "quote", "reason", "confidence"],
                "properties": {
                    "id": {"type": "string"},
                    "quote": {"type": "string"},
                    "reason": {"type": "string"},
                    "confidence": {"type": "number"},
                },
            },
        },
    },
}

FIXONLY_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["sha", "subject", "abstain"],
    "properties": {"sha": {"type": "string"}, "subject": {"type": "string"}, "abstain": {"type": "boolean"}},
}


REPORT_TASK = """A user reported the regression in <report>. No fix exists yet. Your job is to find the commit that INTRODUCED the regression: the commit that `git bisect` would end on.

{history_note}

Rules:
- Answer only with commit ids that appear in <history>. Never invent an id.
- Rank up to 3 candidates, most likely first.
- For each candidate, copy 1-6 lines verbatim from THAT commit's diff that cause the reported behaviour (keep the leading + or -), and explain the causal link from that change to the symptom in at most 3 sentences.
- Use every clue in the report: the symptom, versions that worked and failed, hardware, configuration, log lines and call traces.
- If no commit in <history> plausibly caused the regression, set "abstain" to true."""

RANGE_TASK = """A user reported the regression in <report>. No fix exists yet. <history> lists EVERY one of the {n} non-merge commits between {good} (last good release) and {bad} (first bad), the full range that `git bisect` would have to search. Each line is: id | date | subject | files touched | first sentence of the commit message.{note}

Your job is to find the commit that INTRODUCED the regression: the commit `git bisect` would end on.

Rules:
- Answer only with ids that appear in <history>. Never invent an id.
- Rank up to 5 candidates, most likely first.
- For each candidate, copy its subject exactly as the quote, and explain in at most 3 sentences how that change would produce the reported symptom.
- Use every clue in the report: the symptom, hardware, driver and subsystem names, versions, configuration, log lines and call traces.
- If no commit in <history> plausibly caused the regression, set "abstain" to true."""

SCAN_TASK = """A user reported the regression in <report>. No fix exists yet. <history> lists EVERY one of the {n} commits that touched {path} from {start} until the report, one line each: id | date | subject | files touched. You cannot see the diffs yet.

Choose the commits whose full diffs you want to read in order to find the commit that INTRODUCED the regression (the commit `git bisect` would end on). In the next step you will see the diffs of the commits you choose, in your order, up to about 256,000 tokens (typically 40-100 commits), and you will name the culprit.

Rules:
- Answer only with ids that appear in <history>. Never invent an id.
- List up to 100 ids in "open", most promising first.
- Use every clue in the report: the symptom, versions that worked and failed, hardware, driver and function names, configuration, log lines and call traces."""

SCAN_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["open", "reason"],
    "properties": {"open": {"type": "array", "items": {"type": "string"}}, "reason": {"type": "string"}},
}

REPORT_ONLY_TASK = """A user reported the regression in <report>. Which upstream Linux commit introduced it?
You have no repository access. If you genuinely know the commit, give its 12-character SHA and exact subject line; otherwise abstain. Do not guess."""


def build(case, arm, budget=64000, order="chrono"):
    chosen, idmap, blk = select(case, arm, budget, order)
    fb = fix_block(case)
    if case.get("kind") == "range":
        if arm == "fixonly":
            user = REPORT_ONLY_TASK + "\n\n" + fb
            schema = FIXONLY_SCHEMA
        else:
            note = "" if arm == "whole" else f" A search tool kept only the {len(chosen)} lines that best match the report."
            task = RANGE_TASK.format(n=len(case["pool"]), good=case["good"], bad=case["bad"], note=note)
            hist = "".join(blk[s] for s in chosen)
            user = f"{task}\n\n{fb}\n<history>\n{hist}</history>\n\nReminder of the task:\n{task}\n\n{fb}"
            schema = SCHEMA
        body = dict(
            messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}],
            response_format={"type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": schema}},
        )
        return body, dict(shown=[idmap[s] for s in chosen], est_tokens=ntok(user), n_commits=len(chosen))
    if case.get("kind") == "report":
        if arm == "fixonly":
            user = REPORT_ONLY_TASK + "\n\n" + fb
            schema = FIXONLY_SCHEMA
        else:
            if arm == "scan":
                task = SCAN_TASK.format(n=len(chosen), path=case["path"], start=case["window_start"])
                hist = "".join(header(blk[x]) for x in chosen)
                user = f"{task}\n\n{fb}\n<history>\n{hist}</history>\n\nReminder of the task:\n{task}\n\n{fb}"
                body = dict(
                    messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}],
                    response_format={"type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": SCAN_SCHEMA}},
                )
                return body, dict(shown=[idmap[x] for x in chosen], est_tokens=ntok(user), n_commits=len(chosen))
            if arm in ("whole", "nocul"):
                note = f"<history> contains EVERY commit that touched {case['path']} from {case['window_start']} until the report: {len(chosen)} commits, limited to files under {case['path']}."
            elif arm == "iter":
                note = f"<history> contains the {len(chosen)} commits you chose to open after reading a one-line list of all {len(case['pool'])} commits that touched {case['path']} from {case['window_start']} until the report, limited to files under {case['path']}."
            elif arm == "recent":
                note = f"<history> contains the {len(chosen)} most recent commits that touched {case['path']} before the report, limited to files under {case['path']}."
            else:
                note = f"<history> contains {len(chosen)} commits that a search tool selected from the history of {case['path']} using the report as the query, limited to files under {case['path']}."
            task = REPORT_TASK.format(history_note=note)
            hist = "".join(blk[s] for s in chosen)
            user = f"{task}\n\n{fb}\n<history>\n{hist}</history>\n\nReminder of the task:\n{task}\n\n{fb}"
            schema = SCHEMA
        body = dict(
            messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}],
            response_format={"type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": schema}},
        )
        return body, dict(shown=[idmap[s] for s in chosen], est_tokens=ntok(user), n_commits=len(chosen))
    if arm == "fixonly":
        user = FIXONLY_TASK + "\n\n" + fb
        schema = FIXONLY_SCHEMA
    else:
        note = {
            "whole": f"<history> contains EVERY commit that touched {case['path']} from {case.get('window_start', 'the window start')} until just before the fix: {len(chosen)} commits. Diffs are limited to files under {case['path']} and files the fix touches.",
        }.get(arm, f"<history> contains {len(chosen)} commits that a search tool selected from the history of {case['path']}. Diffs are limited to files under {case['path']} and files the fix touches.")
        task = TASK.format(history_note=note)
        hist = "".join(blk[s] for s in chosen)
        user = f"{task}\n\n{fb}\n<history>\n{hist}</history>\n\nReminder of the task:\n{task}\n\n{fb}"
        schema = SCHEMA
    body = dict(
        messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}],
        response_format={"type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": schema}},
    )
    shown = [idmap[s] for s in chosen]
    return body, dict(shown=shown, est_tokens=ntok(user), n_commits=len(chosen))
