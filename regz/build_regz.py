"""Experiment 2, Regression hunt: find the culprit from the user's original report alone.

Source: regzbot's resolved list (Linux regression tracker), which records the bisected culprit ("introduced:")
and the first report on lore.kernel.org. For each regression whose culprit is a mainline commit since
2024-08-01, fetch the first report, strip everything that names a commit, and pair it with every commit
to the culprit's directory up to the report date.

python regz/build_regz.py --limit 70
"""

import argparse
import email
import email.policy
import hashlib
import json
import random
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pz import gitx  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
MAIL = DATA / "regz_reports"

DROP_LINE = re.compile(
    r"^\s*(#regzbot|git bisect|#\s*(good|bad|first bad commit|skip)|first bad commit|"
    r"\[?[0-9a-f]{40}\]?\s|bisect|commit [0-9a-f]{7,40}\s*$|Fixes:|Link:|Closes:|Reported-by:|Signed-off-by:|Cc:)",
    re.I,
)


def fetch(url):
    MAIL.mkdir(parents=True, exist_ok=True)
    f = MAIL / (hashlib.sha1(url.encode()).hexdigest()[:16] + ".eml")
    if f.exists():
        return f.read_bytes()
    raw = None
    for attempt in range(3):
        try:
            r = httpx.get(url.rstrip("/") + "/raw", timeout=40, follow_redirects=True, headers={"User-Agent": "patient-zero-research/0.1"})
            if r.status_code == 200:
                raw = r.content
                break
        except httpx.HTTPError:
            pass
        time.sleep(3 * (attempt + 1))
    if raw:
        f.write_bytes(raw)
    time.sleep(0.5)  # be polite to lore
    return raw


def body_text(msg):
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain":
                return part.get_content()
        return ""
    return msg.get_content() if msg.get_content_type() == "text/plain" else ""


def clean_report(subject, text):
    out = []
    for line in text.splitlines():
        if line.startswith(">"):
            continue  # quoted text from earlier mails
        if DROP_LINE.search(line):
            continue
        out.append(line)
    t = "\n".join(out)
    t = gitx.SHA_REF.sub("<a commit>", t)
    t = re.sub(r"\n{3,}", "\n\n", t).strip()
    subject = gitx.SHA_REF.sub("<a commit>", subject)
    return subject, t


def leaks(text, culprit_subject):
    low = re.sub(r"\s+", " ", text.lower())
    subj = culprit_subject.lower().strip()
    tail = subj.split(": ")[-1]
    return subj in low or (len(tail) > 18 and tail in low)


def common_dir(files):
    parts = [f.split("/")[:-1] for f in files]
    common = []
    for level in zip(*parts):
        if all(p == level[0] for p in level):
            common.append(level[0])
        else:
            break
    return "/".join(common)


def count(path, until):
    return int(gitx.git("rev-list", "--count", "--no-merges", "--since=2024-08-01", f"--until={until}", "HEAD", "--", path).strip() or 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=70)
    ap.add_argument("--min-pool", type=int, default=150)
    ap.add_argument("--max-pool", type=int, default=2200)
    args = ap.parse_args()
    rows = json.loads((DATA / "regz_ok.json").read_text("utf8"))
    rows.sort(key=lambda r: r["culprit_date"], reverse=True)
    cases, skipped = [], {}

    def skip(why):
        skipped[why] = skipped.get(why, 0) + 1

    for r in rows:
        if len(cases) >= args.limit:
            break
        raw = fetch(r["report"])
        if not raw:
            skip("report not fetched")
            continue
        msg = email.message_from_bytes(raw, policy=email.policy.default)
        subject = str(msg.get("Subject", ""))
        if "PATCH" in subject.upper():
            skip("first message is a patch")
            continue
        try:
            rdate = email.utils.parsedate_to_datetime(msg.get("Date")).astimezone(timezone.utc)
        except Exception:
            skip("no date")
            continue
        try:
            text = body_text(msg) or ""
        except Exception:
            text = ""
        subj, report = clean_report(subject, text)
        if len(report) < 200:
            skip("report too short")
            continue
        if leaks(subj + "\n" + report, r["culprit_subject"]):
            skip("report names the culprit")
            continue
        cdate = datetime.fromisoformat(r["culprit_date"])
        if cdate >= rdate:
            skip("culprit committed after report")
            continue
        until = rdate.strftime("%Y-%m-%dT%H:%M:%SZ")
        if not r["culprit_files"]:
            skip("culprit is a merge or empty")
            continue
        d = common_dir(r["culprit_files"]) or r["culprit_files"][0].split("/")[0]
        n = count(d, until)
        while n < args.min_pool and "/" in d:
            d = d.rsplit("/", 1)[0]
            n = count(d, until)
        if n > args.max_pool:
            skip("directory history too large")
            continue
        pool = [h for h in gitx.git("rev-list", "--no-merges", "--reverse", "--since=2024-08-01", f"--until={until}", "HEAD", "--", d).splitlines() if h]
        if r["culprit_full"] not in pool:
            skip("culprit not in directory history")
            continue
        cid = "RG-" + hashlib.sha1(r["culprit_full"].encode()).hexdigest()[:6].upper()
        cases.append(dict(
            id=cid, path=d, kind="report", report_url=r["report"], report_subject=subj, report=report,
            report_date=rdate.isoformat(), title=r["title"], truth=[r["culprit_full"]], truth_subject=r["culprit_subject"],
            truth_date=r["culprit_date"], fix=None, fix_files=[], pool=pool, window_start="2024-08-01",
            regzbot_fixes=r["fixes"], bisect_mentioned=bool(re.search(r"bisect", text, re.I)),
        ))
        print(cid, d, len(pool), r["culprit_date"][:10], subj[:70], flush=True)
    (DATA / "regz_cases.json").write_text(json.dumps(dict(skipped=skipped, cases=cases), indent=1))
    print(len(cases), "cases; skipped", skipped)


if __name__ == "__main__":
    main()
