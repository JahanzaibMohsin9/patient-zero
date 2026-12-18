"""Scan the kernel CNA's published CVE records (vulns.git) for records whose only origin is the 2005 initial import."""
import collections, glob, json, os, sys
root = sys.argv[1]
INIT = "1da177e4c3f41524e886b7f1b8a0c1fc7321cac2"
rows = []
for f in glob.glob(os.path.join(root, "cve/published/*/*.json")):
    d = json.load(open(f, encoding="utf-8"))
    c = d["containers"]["cna"]
    starts, fixes, files = set(), set(), set()
    for a in c.get("affected", []):
        files.update(a.get("programFiles", []))
        for v in a.get("versions", []):
            if v.get("versionType") == "git":
                starts.add(v.get("version")); fixes.add(v.get("lessThan"))
    rows.append(dict(cve=d["cveMetadata"]["cveId"], unknown_origin=bool(starts) and starts <= {INIT},
                     origins=sorted(starts - {INIT}), fixes=sorted(f for f in fixes if f), files=sorted(files),
                     title=c.get("title", ""), published=d["cveMetadata"].get("datePublished", "")))
json.dump(rows, open(sys.argv[2], "w"), indent=0)
unk = [r for r in rows if r["unknown_origin"]]
print(len(rows), "records;", len(unk), "with only the 2005 origin")
cnt = collections.Counter()
for r in unk:
    for p in {"/".join(f.split("/")[:3]) for f in r["files"]}: cnt[p] += 1
print(cnt.most_common(25))
