"""Second, independent confirmation of each answer key. regzbot records the culprit from the reporter's bisection;
the commit that fixed the regression is written and reviewed by maintainers. This looks for a "Fixes: <culprit>"
or "Revert ... This reverts commit <culprit>" line in the recorded fix commits.

python audit_fixes.py     # needs the kernel clone; writes data/evidence/fix_confirmation.json
"""

import json
import re
from pathlib import Path

from pz import gitx

ROOT = Path(__file__).resolve().parent


def main():
    rows = {r["report"]: r for r in json.loads((ROOT / "data" / "regz_ok.json").read_text("utf8"))}
    out = {}
    for f in ("regz_cases.json", "blind_cases.json"):
        p = ROOT / "data" / f
        if not p.exists():
            continue
        for c in json.loads(p.read_text("utf8"))["cases"]:
            r = rows.get(c["report_url"], {})
            truth = c["truth"][0].lower()
            found, fixes = None, []
            for fx in r.get("fixes") or []:
                try:
                    full = gitx.git("rev-parse", "--verify", "--quiet", fx + "^{commit}").strip()
                    body = gitx.git("show", "-s", "--format=%B", full) if full else ""
                except Exception:
                    full, body = "", ""
                fixes.append(full[:12] or fx)
                for m in re.finditer(r"(?im)^\s*(fixes:\s*|this reverts commit\s+)([0-9a-f]{8,40})", body):
                    if truth.startswith(m.group(2).lower()):
                        found = ("Fixes: tag" if m.group(1).lower().startswith("fixes") else "revert") + " in " + full[:12]
            out[c["id"]] = dict(fix_commits=fixes, confirmed_by=found, fix_in_clone=any(len(x) == 12 for x in fixes))
    (ROOT / "data" / "evidence" / "fix_confirmation.json").write_text(json.dumps(out, indent=1, sort_keys=True), "utf8")
    rg = {k: v for k, v in out.items() if k.startswith("RG-")}
    print("RG cases", len(rg), "confirmed by fix", sum(1 for v in rg.values() if v["confirmed_by"]), "fix in clone", sum(1 for v in rg.values() if v["fix_in_clone"]))


if __name__ == "__main__":
    main()
