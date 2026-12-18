"""Release ranges from git tags: the first mainline release that contains a commit."""

import re
from functools import lru_cache

from . import gitx

REL = re.compile(r"^v(\d+)\.(\d+)$")


@lru_cache(maxsize=None)
def first_release(sha):
    """Oldest final mainline tag (vX.Y, no -rc) that contains sha, or None if not yet released."""
    out = gitx.git("tag", "--contains", sha, check=False)
    best = None
    for t in out.split():
        m = REL.match(t)
        if m:
            key = (int(m.group(1)), int(m.group(2)))
            if best is None or key < best[0]:
                best = (key, t)
    return best[1] if best else None


def affected(introducing, fix):
    return dict(first=first_release(introducing), fixed_in=first_release(fix))
