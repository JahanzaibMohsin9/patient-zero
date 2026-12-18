"""Cache both git-blame baselines for every case in data/blame.json."""
import json
from concurrent.futures import ThreadPoolExecutor
from pz import blame
cs = json.load(open("data/cases.json"))["cases"]
def one(c):
    return c["id"], {m: blame.rank(c["fix"], m) for m in ("bszz", "context")}
with ThreadPoolExecutor(4) as ex:
    res = dict(ex.map(one, cs))
json.dump(res, open("data/blame.json", "w"), indent=0)
for m in ("bszz", "context"):
    for kind in ("add-only", "modify", None):
        sel = [c for c in cs if kind in (None, c["fix_kind"])]
        h = sum(bool(res[c["id"]][m]) and res[c["id"]][m][0] in c["truth"] for c in sel)
        h3 = sum(bool(set(res[c["id"]][m][:3]) & set(c["truth"])) for c in sel)
        print(m, kind or "all", f"hit1 {h}/{len(sel)} hit3 {h3}/{len(sel)}")
