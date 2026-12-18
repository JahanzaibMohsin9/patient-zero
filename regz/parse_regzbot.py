"""Parse regzbot's resolved-regressions page into rows: culprit, tree, title, first report link, fix commits.

python regz/parse_regzbot.py resolved.html data/regz_rows.json
"""
import html, json, re, sys

src, dst = sys.argv[1], sys.argv[2]
s = open(src, encoding="utf8", errors="replace").read()
rows = []
for chunk in s.split('<tr style="vertical-align:top;">')[1:]:
    m = re.search(r'torvalds/linux\.git/commit/\?h=master&amp;id=([0-9a-f]{8,40})"', chunk[:1500])
    culprit = m.group(1) if m else None
    ver = re.search(r"<div>\((v[^)<]+)\)</div>", chunk[:1500])
    tree = re.findall(r'<td style="width: 100px;">([^<]+)</td>', chunk)
    title = re.search(r"<strong><i>(.*?)</i></strong>", chunk)
    earliest = re.search(r'Earliest &amp; latest <a [^>]*>activity</a>: <a href="(https://lore\.kernel\.org/[^"]+)"', chunk)
    intro = re.findall(r">introduced: ([0-9a-f]{8,40})", chunk)
    fixes = re.findall(r">fix: ([0-9a-f]{8,40})", chunk)
    resolved = re.search(r"<strong>Marked resolved: </strong><a [^>]*><i>(.*?)</i>", chunk)
    dup = "[is a duplicate]" in chunk
    rows.append(dict(culprit=culprit or (intro[0] if intro else None), introduced=intro, version=ver.group(1) if ver else None,
                     tree=tree[-1].strip() if tree else None, title=html.unescape(title.group(1)) if title else None,
                     report=earliest.group(1) if earliest else None, fixes=fixes,
                     resolved_note=html.unescape(resolved.group(1)) if resolved else None, duplicate=dup))
json.dump(rows, open(dst, "w"), indent=0)
from collections import Counter
print(len(rows), "rows;", Counter(r["tree"] for r in rows).most_common(5))
print("with culprit+report+fix:", sum(1 for r in rows if r["culprit"] and r["report"] and r["fixes"] and not r["duplicate"]))
