"""Helper for run_blind.py: the small requests (<= 256k tokens) of the blind benchmark, in a second process with a
low in-flight budget, so they are not queued behind the 2.5M-token full-history requests. Outputs that already exist
are skipped, exactly as in run.py.

PZ_MAX_INFLIGHT=800000 python run_small.py
"""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import run
from run_blind import job, log

ROOT = Path(__file__).resolve().parent


def main():
    cases = json.loads((ROOT / "data" / "blind_cases.json").read_text("utf8"))["cases"][::-1]  # newest pools first: run_blind.py works from the front
    with ThreadPoolExecutor(3) as ex:
        for c in cases:
            for arm, budget in [("fixonly", 0), ("scan", 0), ("bm25", 256000), ("bm25", 64000), ("mq", 256000)]:
                ex.submit(job, c, arm, budget)
    with ThreadPoolExecutor(3) as ex:
        for c in cases:
            scan = run.out_path(c, "scan", 0, "chrono", "high")
            if scan.exists() and json.loads(scan.read_text("utf8")).get("content"):
                ex.submit(job, c, "iter", 256000)
            if (ROOT / "data" / "embed" / f"{c['id']}.json").exists():
                ex.submit(job, c, "hyb", 256000)
    log("small done")


if __name__ == "__main__":
    main()
