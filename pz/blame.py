"""B-SZZ baselines with git blame, no model.

bszz:     blame the lines the fix deletes or modifies, in the fix's parent.
context:  bszz, plus for pure insertions blame the line directly above and below
          the insertion point (the usual way to give SZZ something to work on).
Rank blamed commits by number of blamed lines, ties broken by recency.
"""

import re
from collections import Counter

from . import gitx

HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", re.M)


def hunks(fix):
    out = gitx.git("show", "--format=", "-U0", "--no-color", "--no-renames", fix)
    current = None
    for line in out.splitlines():
        if line.startswith("--- "):
            current = None if line == "--- /dev/null" else line[6:] if line.startswith("--- a/") else None
        m = HUNK.match(line)
        if m and current:
            start = int(m.group(1))
            count = int(m.group(2)) if m.group(2) is not None else 1
            yield current, start, count


def blame_lines(rev, path, lo, hi, counter, boundary):
    if hi < lo:
        return
    out = gitx.git("blame", "--porcelain", "-L", f"{lo},{hi}", rev, "--", path, check=False)
    sha = None
    for line in out.splitlines():
        if re.match(r"^[0-9a-f]{40} \d+ \d+", line):
            sha = line[:40]
            counter[sha] += 1
        elif line == "boundary" and sha:
            boundary.add(sha)


def rank(fix, mode):
    parent = f"{fix}^"
    counter, boundary = Counter(), set()
    for path, start, count in hunks(fix):
        if count > 0:
            blame_lines(parent, path, start, start + count - 1, counter, boundary)
        elif mode == "context":
            # pure insertion after old line `start`: blame the neighbours
            blame_lines(parent, path, max(start, 1), start + 1, counter, boundary)
    for b in boundary:
        counter.pop(b, None)  # shallow-clone boundary: real origin is older than the window
    if not counter:
        return []
    dates = {s: gitx.meta(s)["date"] for s in counter}
    recent_first = sorted(counter, key=lambda s: dates[s], reverse=True)
    return sorted(recent_first, key=lambda s: -counter[s])
