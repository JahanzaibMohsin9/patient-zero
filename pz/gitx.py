"""Small git helpers. Every call goes through `git` so results are reproducible."""

import os
import re
import subprocess

REPO = os.environ.get("PZ_REPO", "D:/kernel/linux")

TRAILER = re.compile(
    r"^\s*(Fixes|Link|Closes|Cc|Reported-by|Tested-by|Reviewed-by|Acked-by|"
    r"Signed-off-by|Suggested-by|Co-developed-by|Reported-and-tested-by|"
    r"Debugged-by|Analyzed-by|Message-ID|Message-Id|Bisected-by|Stable-dep-of|"
    r"Assisted-by|Originally-by|Requested-by|Reviewed-and-tested-by|"
    r"Tested-and-reviewed-by|Co-authored-by|BugLink|Patch-mainline|"
    r"Upstream-commit|Closes-bug|Generated-by|Signed-off-by)\s*:.*$",
    re.I | re.M,
)
SHA_REF = re.compile(
    r"(?:\bcommit\s+[0-9a-f]{7,40}\b|\b(?=[0-9a-f]*[a-f])(?=[0-9a-f]*\d)[0-9a-f]{10,40}\b)"
    r"(?:\s*\(\s*\"[^\"]{0,300}\"\s*\))?",
    re.I | re.S,
)
FIXES = re.compile(r"^\s*Fixes:\s*([0-9a-f]{7,40})", re.I | re.M)


def git(*args, check=True, input=None, lazy=True):
    import time

    env = None if lazy else dict(os.environ, GIT_NO_LAZY_FETCH="1")

    for attempt in range(8):
        out = subprocess.run(
            ["git", "-C", REPO, *args],
            capture_output=True,
            input=input,
            check=False,
            env=env,
        )
        err = out.stderr.decode(errors="replace")
        if out.returncode and "promisor remote" in err and attempt < 7:
            time.sleep(15)  # lazy blob fetch hit a network hiccup
            continue
        break
    if check and out.returncode:
        raise RuntimeError(f"git {' '.join(args[:4])}: {out.stderr.decode(errors='replace')[:400]}")
    return out.stdout.decode("utf-8", errors="replace")


def resolve(prefix):
    try:
        return git("rev-parse", "--verify", "--quiet", f"{prefix}^{{commit}}", lazy=False).strip() or None
    except RuntimeError:
        return None


def message(sha):
    return git("log", "-1", "--format=%B", sha)


def meta(sha):
    out = git("log", "-1", "--format=%H%x00%an%x00%cI%x00%s", sha).rstrip("\n")
    h, an, date, subject = out.split("\x00")
    return dict(sha=h, author=an, date=date, subject=subject)


def clean_message(text):
    """Remove trailers (including Fixes:) and replace commit references with a placeholder."""
    text = TRAILER.sub("", text)
    text = SHA_REF.sub("<an earlier commit>", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text


def files(sha):
    return [f for f in git("diff-tree", "--no-commit-id", "--name-only", "-r", "--root", sha).splitlines() if f]


def patch(sha, paths, max_chars):
    body = git("show", "--format=", "--no-color", "-U3", sha, "--", *paths)
    if len(body) > max_chars:
        cut = body[:max_chars]
        rest = body[max_chars:].count("\n")
        body = cut + f"\n[diff truncated here: {rest} more lines not shown]\n"
    return body
