"""Leakage check for everything the site shows before Reveal. Fails (exit 1) if a case's title, report subject,
report or scope contains a prefix (7+ hex characters) of the recorded culprit's SHA, the culprit's subject, or
75% or more of the culprit subject's words. The truth itself lives in the case file's "truth" field, which the page
only renders after Reveal.

One exception is allowed, and reported as WARN rather than hidden: a report whose own subject, as the user wrote it,
paraphrases the culprit (the 75%-of-words rule only; a SHA prefix or the verbatim subject still fails). Those cases are
listed in DISCLOSED with the reason, kept in the benchmark, and counted in the "report paraphrases the culprit
subject" subset of RESULTS.md.

python check_public.py
"""

import json
import re
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent / "docs" / "data"
HEX = re.compile(r"\b[0-9a-f]{7,40}\b", re.I)
PRE = ("title", "report_subject", "report", "scope")
WORDS = "75% of the culprit subject's words"
DISCLOSED = {
    "EC26BF": "the reporter's own subject says 'after accepting V1 calibration data without CRC', which describes the culprit "
              "'ALSA: hda/tas2781: Accept V1 calibration data without CRC'. Real report, kept, disclosed as a paraphrase case.",
}


def words(t):
    return re.findall(r"[a-z0-9_]{3,}", t.lower())


def problems(case):
    sha = case["truth"]["sha"].lower()
    subj = case["truth"]["subject"].lower()
    tail = subj.split(": ")[-1]
    tw = words(tail)
    out = []
    for f in PRE:
        t = case.get(f) or ""
        if any(sha.startswith(h.lower()) for h in HEX.findall(t)):
            out.append(f"{f}: culprit SHA prefix")
        if tail and len(tail) > 18 and tail in t.lower():
            out.append(f"{f}: culprit subject")
        if f in ("title", "report_subject") and len(tw) >= 4 and sum(w in set(words(t)) for w in tw) / len(tw) >= 0.75:
            out.append(f"{f}: {WORDS}")
    return out


def main():
    index = json.loads((OUT / "index.json").read_text("utf8"))
    bad = warn = 0
    for row in index:
        case = json.loads((OUT / "case" / f"{row['id']}.json").read_text("utf8"))
        p = problems(case)
        if row["title"] != case["title"]:
            p.append("index title differs from case title")
        if p and row["id"].split("-")[-1] in DISCLOSED and all(x.endswith(WORDS) for x in p):
            warn += 1
            print("WARN", row["id"], "; ".join(p), "-", DISCLOSED[row["id"].split("-")[-1]])
        elif p:
            bad += 1
            print("FAIL", row["id"], "; ".join(p))
    print(f"{len(index)} cases checked, {bad} with pre-reveal leakage, {warn} disclosed paraphrase warnings")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
