"""Fetch, in one batch, every blob version the cases' prompts need outside the sparse subsystems."""
import json, os, subprocess, sys
REPO = "D:/kernel/linux"
env = dict(os.environ, GIT_NO_LAZY_FETCH="1")
def g(*a, inp=None):
    return subprocess.run(["git", "-C", REPO, *a], capture_output=True, input=inp, env=env).stdout.decode(errors="replace")
cases = []
for f in sys.argv[1:]:
    cases += json.load(open(f))["cases"]
extra = sorted({f for c in cases for f in c["fix_files"] if not f.startswith(c["path"].rstrip("/") + "/")})
print(len(extra), "extra paths")
commits = [h for h in g("rev-list", "--no-merges", "--since=2024-07-15", "HEAD", "--", *extra).split() if h]
commits += [c["fix"] for c in cases]
print(len(commits), "commits")
blobs = set()
for c in commits:
    for rev in (c, c + "^"):
        for line in g("ls-tree", "-r", rev, "--", *extra).splitlines():
            parts = line.split()
            if len(parts) >= 3 and parts[1] == "blob":
                blobs.add(parts[2])
out = g("cat-file", "--batch-check", inp=("\n".join(blobs) + "\n").encode())
missing = [l.split()[0] for l in out.splitlines() if l.endswith("missing")]
print(len(blobs), "blobs;", len(missing), "missing")
if missing:
    r = subprocess.run(["git", "-C", REPO, "-c", "fetch.negotiationAlgorithm=noop", "fetch", "origin", "--no-tags", "--no-write-fetch-head",
                        "--recurse-submodules=no", "--filter=blob:none", "--stdin"], input=("\n".join(missing) + "\n").encode(), capture_output=True)
    print("fetch exit", r.returncode, r.stderr.decode(errors="replace")[-300:])
