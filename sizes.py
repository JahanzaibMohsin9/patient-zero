"""Estimate whole-history prompt size per case (cl100k tokens; Savant's own count is reported per run)."""
import json, sys
from concurrent.futures import ThreadPoolExecutor
from pz import pack
cs = json.load(open("data/cases.json"))["cases"]
def one(c):
    body, info = pack.build(c, "whole")
    return c["id"], c["path"], len(c["pool"]), info["est_tokens"]
with ThreadPoolExecutor(6) as ex:
    rows = list(ex.map(one, cs))
json.dump(rows, open("data/sizes.json", "w"), indent=0)
for r in rows: print(*r, flush=True)
print("max", max(r[3] for r in rows), "mean", sum(r[3] for r in rows)//len(rows))
