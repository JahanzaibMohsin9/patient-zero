"""Run experiment 2 (early warning) and score it.

Arms (same model, same instructions, same output format):
  history   older history + recent commits, one request (long context)
  recent    recent commits only, one request
  single    each recent commit reviewed alone, one request per commit; ranked by stated risk

python run_warning.py run --arms history,recent,single
python run_warning.py score
"""

import argparse
import json
import random
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from pz import gitx, pack, savant

ROOT = Path(__file__).parent
DATA = ROOT / "data"
OUT = DATA / "warning_runs"
TOP_K = 10

SYSTEM = (
    "You are a senior Linux kernel reviewer. You read patches the way a maintainer does before a release: "
    "looking for real defects (races, use-after-free, leaks, missing checks, wrong error paths, broken "
    "invariants established elsewhere), not style. You answer only from the material provided."
)

TASK = """<recent> holds {n} commits merged to {path} in the {days} days before {cutoff}. {history_note}

Some of the commits in <recent> introduced bugs that kernel developers later had to fix. Rank the {k} commits in <recent> most likely to need a follow-up fix.

For each, give:
- id: the commit id from <recent> (never from <history>)
- file and function where the defect is
- defect: the concrete failure (what goes wrong, under what condition), in at most 3 sentences
- quote: 1-6 lines copied verbatim from that commit's diff that carry the defect (keep the leading + or -)
- risk: probability from 0 to 1 that this commit will need a fix

Prefer defects you can tie to specific code. Where an older commit in <history> established a rule (locking, lifetime, size limit, protocol requirement) that a recent commit breaks, say which rule."""

SINGLE_TASK = """<recent> holds one commit merged to {path} shortly before {cutoff}.

Some commits introduce bugs that kernel developers later have to fix. Assess this one.
Give: risk (probability 0 to 1 that it will need a follow-up fix), and if risk >= 0.2 the file, function, defect (at most 3 sentences) and a 1-6 line verbatim quote from its diff (keep the leading + or -). Otherwise use empty strings."""

ITEM = {
    "type": "object",
    "additionalProperties": False,
    "required": ["id", "file", "function", "defect", "quote", "risk"],
    "properties": {k: {"type": "string"} for k in ("id", "file", "function", "defect", "quote")} | {"risk": {"type": "number"}},
}
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["flags"], "properties": {"flags": {"type": "array", "items": ITEM}}}
SINGLE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["risk", "file", "function", "defect", "quote"],
    "properties": {"risk": {"type": "number"}, "file": {"type": "string"}, "function": {"type": "string"}, "defect": {"type": "string"}, "quote": {"type": "string"}},
}


def ids(task):
    rng = random.Random(task["id"])
    c = rng.sample(range(1000, 10000), len(task["candidates"]))
    h = rng.sample(range(1000, 100000), len(task["history"]))
    return {s: f"R{n}" for s, n in zip(task["candidates"], c)}, {s: f"H{n}" for s, n in zip(task["history"], h)}


def blocks(task, shas, idm):
    return "".join(pack.commit_block(s, idm[s], [task["path"]]) for s in shas)


def body_for(task, arm, sha=None):
    rid, hid = ids(task)
    if arm == "single":
        user = SINGLE_TASK.format(path=task["path"], cutoff=task["cutoff"]) + "\n\n<recent>\n" + blocks(task, [sha], rid) + "</recent>"
        schema = SINGLE_SCHEMA
    else:
        days = 61
        if arm == "history":
            note = f"<history> holds every earlier commit to {task['path']} since {task['window_start']} ({len(task['history'])} commits): use it to learn the subsystem's rules."
            hist = "<history>\n" + blocks(task, task["history"], hid) + "</history>\n\n"
        else:
            note = ""
            hist = ""
        task_text = TASK.format(n=len(task["candidates"]), path=task["path"], days=days, cutoff=task["cutoff"], history_note=note, k=TOP_K)
        user = task_text + "\n\n" + hist + "<recent>\n" + blocks(task, task["candidates"], rid) + "</recent>\n\nReminder of the task:\n" + task_text
        schema = SCHEMA
    body = dict(
        messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}],
        response_format={"type": "json_schema", "json_schema": {"name": "flags", "strict": True, "schema": schema}},
    )
    return body, pack.ntok(user) if arm != "single" else len(user) // 3


def path_for(task, arm, sha=None):
    return OUT / task["id"] / (f"{arm}.json" if arm != "single" else f"single/{sha[:12]}.json")


def run_one(task, arm, effort, sha=None):
    out = path_for(task, arm, sha)
    if out.exists() and json.loads(out.read_text("utf8")).get("content"):
        return out, "cached"
    body, est = body_for(task, arm, sha)
    content, meta = savant.call(body, est, effort=effort, max_tokens=24000, timeout=1200)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(dict(task=task["id"], arm=arm, sha=sha, content=content, meta=meta, est_tokens=est), indent=1), "utf8")
    return out, f"{meta.get('prompt_tokens') or meta.get('error')} tok {meta.get('seconds')}s"


def cmd_run(args):
    tasks = json.loads((DATA / "warning.json").read_text("utf8"))["tasks"]
    if args.only:
        tasks = [t for t in tasks if t["id"] in set(args.only.split(","))]
    jobs = []
    for t in tasks:
        for arm in args.arms.split(","):
            if arm == "single":
                jobs += [(t, arm, args.effort, s) for s in t["candidates"]]
            else:
                jobs.append((t, arm, args.effort, None))
    print(len(jobs), "jobs", flush=True)
    with ThreadPoolExecutor(args.workers) as ex:
        futs = {ex.submit(run_one, *j): j for j in jobs}
        done = 0
        for f in as_completed(futs):
            j = futs[f]
            done += 1
            try:
                _, msg = f.result()
                if j[1] != "single" or done % 50 == 0:
                    print(done, j[0]["id"], j[1], msg, flush=True)
            except Exception as e:
                print("FAILED", j[0]["id"], j[1], repr(e)[:300], file=sys.stderr, flush=True)


def norm(s):
    return re.sub(r"\s+", " ", s.strip())


def located(flag, fixes):
    """The later fix touches the flagged file and mentions the flagged function in its diff."""
    fn = re.sub(r"\(.*", "", (flag.get("function") or "")).strip()
    fl = (flag.get("file") or "").strip()
    for fx in fixes:
        diff = gitx.git("show", "--format=", "-U3", fx)
        files_ok = not fl or any(f.endswith(fl.split("/")[-1]) for f in gitx.files(fx))
        if files_ok and fn and fn in diff:
            return True
    return False


def cmd_score(args):
    tasks = json.loads((DATA / "warning.json").read_text("utf8"))["tasks"]
    rows, flags_out = [], []
    for t in tasks:
        rid, _ = ids(t)
        rev = {v: k for k, v in rid.items()}
        truth = t["truth"]
        for arm in ("history", "recent", "single"):
            ranked = []
            if arm == "single":
                d = OUT / t["id"] / "single"
                if not d.exists():
                    continue
                items = []
                for s in t["candidates"]:
                    f = d / f"{s[:12]}.json"
                    if not f.exists():
                        continue
                    rec = json.loads(f.read_text("utf8"))
                    try:
                        a = json.loads(rec["content"])
                    except Exception:
                        continue
                    items.append((a.get("risk", 0), s, a))
                items.sort(key=lambda x: -x[0])
                ranked = [(s, a) for _, s, a in items[:TOP_K]]
                if len(items) < len(t["candidates"]) * 0.9:
                    continue
            else:
                f = OUT / t["id"] / f"{arm}.json"
                if not f.exists():
                    continue
                rec = json.loads(f.read_text("utf8"))
                try:
                    a = json.loads(rec["content"])
                except Exception:
                    a = {"flags": []}
                seen = set()
                for fl in a.get("flags", []):
                    s = rev.get(fl.get("id", "").strip())
                    if s and s not in seen:
                        seen.add(s)
                        ranked.append((s, fl))
                ranked = ranked[:TOP_K]
            hits = [s for s, _ in ranked if s in truth]
            loc = [s for s, fl in ranked if s in truth and located(fl, truth[s])]
            rows.append(dict(task=t["id"], path=t["path"], cutoff=t["cutoff"], arm=arm, n=len(t["candidates"]), positives=len(truth), flagged=len(ranked), hits=len(hits), located=len(loc)))
            for s, fl in ranked:
                flags_out.append(dict(task=t["id"], arm=arm, sha=s, subject=gitx.meta(s)["subject"], later_fixed=s in truth, fixes=truth.get(s, []), **{k: fl.get(k) for k in ("file", "function", "defect", "quote", "risk")}))
    (DATA / "warning_scores.json").write_text(json.dumps(dict(rows=rows, flags=flags_out), indent=1))
    by = {}
    for r in rows:
        b = by.setdefault(r["arm"], dict(tasks=0, flagged=0, hits=0, located=0, positives=0, expected=0.0))
        b["tasks"] += 1
        b["flagged"] += r["flagged"]
        b["hits"] += r["hits"]
        b["located"] += r["located"]
        b["positives"] += r["positives"]
        b["expected"] += r["flagged"] * r["positives"] / max(r["n"], 1)
    for arm, b in by.items():
        print(f"{arm:8} tasks {b['tasks']:2} flagged {b['flagged']:3} hits {b['hits']:2} located {b['located']:2} of {b['positives']} positives; random expectation {b['expected']:.1f}")
    for r in rows:
        print(r)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--arms", default="history,recent")
    r.add_argument("--effort", default="high")
    r.add_argument("--only", default="")
    r.add_argument("--workers", type=int, default=8)
    sub.add_parser("score")
    args = ap.parse_args()
    {"run": cmd_run, "score": cmd_score}[args.cmd](args)


if __name__ == "__main__":
    main()
