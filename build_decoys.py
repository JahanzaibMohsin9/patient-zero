"""Decoy cases: real fixes whose Fixes: origin is OLDER than the history window.
The only right answer is to abstain. Appends to data/cases.json with truth=[] and decoy=True."""
import hashlib, json, random
from pz import gitx
from build_cases import candidates, pool_for, kind
cases_doc = json.load(open("data/cases.json"))
have = {c["fix"] for c in cases_doc["cases"]}
W = cases_doc["args"]["window_start"]
out = []
for path in sorted({c["path"] for c in cases_doc["cases"]}):
    found = []
    for fix in candidates(path, "2026-07-01", "2026-12-18"):
        if fix in have or gitx.meta(fix)["subject"].lower().startswith("revert"):
            continue
        raw = gitx.message(fix)
        prefixes = gitx.FIXES.findall(raw)
        if not prefixes:
            continue
        resolved = [gitx.resolve(p) for p in prefixes]
        # every target must be outside the clone (older than the shallow boundary, 2024-07-01)
        if any(resolved):
            continue
        found.append(fix)
    rng = random.Random(f"decoy:{path}")
    for fix in rng.sample(found, min(3, len(found))):
        fm = gitx.meta(fix)
        ff = gitx.files(fix)
        out.append(dict(id="PZ-D" + hashlib.sha1(fix.encode()).hexdigest()[:5].upper(), path=path, fix=fix, fix_date=fm["date"],
                        fix_subject=fm["subject"], fix_files=ff, fix_kind=kind(fix, ff), named_in_text=False, truth=[],
                        all_fixes_targets=[p for p in gitx.FIXES.findall(gitx.message(fix))], pool=pool_for(fix, path, W),
                        truth_age_days=None, window_start=W, decoy=True, truth_date=None, truth_index=[]))
    print(path, "eligible decoys", len(found), flush=True)
cases_doc["cases"] = [c for c in cases_doc["cases"] if not c.get("decoy")] + out
json.dump(cases_doc, open("data/cases.json", "w"), indent=1)
print(len(out), "decoys added")
