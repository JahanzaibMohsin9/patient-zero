"""Write the results tables in README.md and RESULTS.md from data/eval/metrics.json, so no number is typed by hand.

python sync_docs.py           # rewrite every <!-- BEGIN:name --> ... <!-- END:name --> block
python sync_docs.py --check   # fail if a block differs from what metrics.json gives
"""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).parent
M = json.loads((ROOT / "data" / "eval" / "metrics.json").read_text("utf8"))
SHORT = {"whole": "Savant, whole history (1 request)", "bm25256k": "Savant on BM25 top 256k tokens", "bm2564k": "Savant on BM25 top 64k tokens",
         "recent64k": "Savant on the most recent 64k tokens", "filehist64k": "Savant on `git log` of the fixed files (64k)",
         "fixonly": "Savant, no history (memory check)", "bm25-alone": "BM25 ranking alone, no model", "blame-context": "`git blame` + neighbouring lines",
         "blame-bszz": "`git blame` (B-SZZ)"}


def S(exp, stratum="all"):
    return M["experiments"][exp]["strata"][stratum]


def A(exp, stratum="all"):
    return {a["arm"]: a for a in S(exp, stratum)["arms"]}


def P(exp, b, stratum="all"):
    return next(p for p in S(exp, stratum)["paired"] if p["b"] == b)


def wl(h):
    return f"{h['wins']} win{'s' if h['wins'] != 1 else ''}, {h['losses']} loss{'es' if h['losses'] != 1 else ''}"


def pc(k, n):
    return f"{round(100 * k / n)}%" if n else "–"


def tok(x):
    return f"{round(x):,}" if x else "0"


def arm_table(exp, stratum="all", ks=(1, 3)):
    s = S(exp, stratum)
    head = "| Method | Top 1 (95% CI) | " + " | ".join(f"Top {k}" for k in ks[1:]) + " | Answered | Abstained | Culprit in input | Quote verified | Mean input tokens | Mean s |"
    rows = [head, "|" + "---|" * (head.count("|") - 1)]
    for a in s["arms"]:
        model = a["calls_per_case"] > 0
        lo, hi = a["hit1_ci95"]
        name = f"**{SHORT[a['arm']]}**" if a["arm"] == "whole" else SHORT[a["arm"]]
        top1 = f"**{a['hit1']}/{a['scheduled']}** ({pc(a['hit1'], a['scheduled'])}, {round(lo * 100)}–{round(hi * 100)}%)" if a["arm"] == "whole" else f"{a['hit1']}/{a['scheduled']} ({pc(a['hit1'], a['scheduled'])}, {round(lo * 100)}–{round(hi * 100)}%)"
        inp = "–" if a["arm"].startswith("blame") or a["arm"] == "fixonly" else f"{a['truth_in_input']}/{a['scheduled']}"
        rows.append(f"| {name} | {top1} | " + " | ".join(f"{a['hit' + str(k)]}/{a['scheduled']}" for k in ks[1:])
                    + f" | {a['completed']}/{a['scheduled']} | {a['abstain'] if model else '–'} | {inp} | "
                    + (f"{a['quote_verified']}/{a['quote_checked']}" if a["quote_checked"] else "–")
                    + f" | {tok(a['mean_input_tokens'])} | {round(a['mean_seconds']) if a['mean_seconds'] else '–'} |")
    return "\n".join(rows)


def paired_table(exp, stratum="all"):
    rows = ["| Whole history vs | Pairs | Whole right | Other right | Only whole / only other / same | Difference (95% CI) | Exact McNemar p |", "|---|---|---|---|---|---|---|"]
    for p in S(exp, stratum)["paired"]:
        h = p["hit1"]
        d = lambda x: f"{'+' if x >= 0 else '−'}{abs(round(x * 100))}"
        rows.append(f"| {SHORT[p['b']]} | {p['n']} | {h['a']} | {h['b']} | {h['wins']} / {h['losses']} / {h['ties']} | {d(h['diff'])} pts ({d(h['diff_ci95'][0])} to {d(h['diff_ci95'][1])}) | {h['mcnemar_p']} |")
    return "\n".join(rows)


def strata_table(exp, strata, arms):
    head = "| Subset | Cases | " + " | ".join(SHORT[a] for a in arms) + " |"
    rows = [head, "|" + "---|" * (len(arms) + 2)]
    for st in strata:
        if st not in M["experiments"][exp]["strata"]:
            continue
        aa = A(exp, st)
        rows.append(f"| {st} | {S(exp, st)['cases']} | " + " | ".join(f"{aa[a]['hit1']}/{aa[a]['scheduled']}" if a in aa else "–" for a in arms) + " |")
    return "\n".join(rows)


def context_table():
    st = "every method answered"
    aa = A("dir", st)
    rows = [f"| Input ({S('dir', st)['cases']} cases where every method answered) | Culprit in input | Top 1 | Top 3 | Mean input tokens | Mean latency, s | Calls per case |", "|---|---|---|---|---|---|---|"]
    for a in ["recent64k", "bm2564k", "bm25256k", "whole"]:
        m = aa[a]
        rows.append(f"| {SHORT[a]} | {m['truth_in_input']}/{m['scheduled']} | {m['hit1']}/{m['scheduled']} | {m['hit3']}/{m['scheduled']} | {tok(m['mean_input_tokens'])} | {round(m['mean_seconds'])} | 1 |")
    return "\n".join(rows)


def headline():
    a, p = A("dir"), P("dir", "bm2564k")
    miss = A("dir", "BM25-64k input missed the culprit")
    h = p["hit1"]
    return (f"| Benchmark (cases) | Savant, whole history in one request | Savant on BM25 top 64k | Paired, whole vs 64k |\n|---|---|---|---|\n"
            f"| **Report → culprit, subsystem history with full diffs** ({S('dir')['cases']}) | **{a['whole']['hit1']}/{a['whole']['scheduled']} first** ({pc(a['whole']['hit1'], a['whole']['scheduled'])}), {a['whole']['hit3']} in top 3; median {round(a['whole']['median_input_tokens'] / 1000):,}k tokens, up to {a['whole']['max_input_tokens'] / 1e6:.1f}M | {a['bm2564k']['hit1']}/{a['bm2564k']['scheduled']} first ({pc(a['bm2564k']['hit1'], a['bm2564k']['scheduled'])}); culprit in its input {a['bm2564k']['truth_in_input']}/{a['bm2564k']['scheduled']} | {wl(h)}, {h['ties']} ties; p = {h['mcnemar_p']} |\n"
            f"| Report → culprit, release range, one line per commit ({S('range')['cases']}) | {A('range')['whole']['hit1']}/{A('range')['whole']['scheduled']} first | {A('range')['bm2564k']['hit1']}/{A('range')['bm2564k']['scheduled']} first | {wl(P('range', 'bm2564k')['hit1'])}; p = {P('range', 'bm2564k')['hit1']['mcnemar_p']} |\n"
            f"| Fix → introducing commit, `Fixes:` tag hidden ({S('fix')['cases']}) | {A('fix')['whole']['hit1']}/{A('fix')['whole']['scheduled']} first | {A('fix')['bm2564k']['hit1']}/{A('fix')['bm2564k']['scheduled']} first | {wl(P('fix', 'bm2564k')['hit1'])}; p = {P('fix', 'bm2564k')['hit1']['mcnemar_p']} |\n\n"
            f"Where the 64k selection left the culprit out ({S('dir', 'BM25-64k input missed the culprit')['cases']} of {S('dir')['cases']} regressions), the whole history still named it first in "
            f"{miss['whole']['hit1']} of {miss['whole']['completed']}. Given the report alone, with no history, Savant named {a['fixonly']['hit1']} of {a['fixonly']['scheduled']}. "
            f"`git blame` heuristics get {A('fix')['blame-context']['hit1']}/{A('fix')['blame-context']['scheduled']} on the fix task, and BM25 alone gets {a['bm25-alone']['hit1']}/{a['bm25-alone']['scheduled']} on the primary benchmark.")


def leak():
    L = json.loads((ROOT / "data" / "evidence" / "leak_audit.json").read_text("utf8"))
    cases = [c["id"] for c in json.loads((ROOT / "data" / "regz_cases.json").read_text("utf8"))["cases"] if c["id"] not in M["experiments"]["dir"]["excluded"]]
    n = len(cases)
    cnt = lambda k: sum(1 for c in cases if L[c].get(k))
    a = A("dir")
    q, nq = A("dir", "report quotes culprit code"), A("dir", "report does not quote culprit code")
    return (f"- **Culprit's subject in the report:** {cnt('subject_in_report')} of {n}. Reports that named it were dropped while building.\n"
            f"- **Culprit's SHA in the report:** {cnt('sha_in_report')} of {n}.\n"
            f"- **Culprit committed before the report:** {cnt('culprit_before_report')} of {n}. The pool ends at the report, so the fix is never a candidate.\n"
            f"- **Report quotes a changed line of the culprit's diff:** {cnt('quotes_culprit_code')} of {n}. This is usually an error string or a config option the culprit added. "
            f"These cases stay in, because real reports contain such strings, and they are reported as a subset: whole history {q['whole']['hit1']}/{q['whole']['scheduled']} on them and {nq['whole']['hit1']}/{nq['whole']['scheduled']} on the rest; "
            f"BM25 64k {q['bm2564k']['hit1']}/{q['bm2564k']['scheduled']} and {nq['bm2564k']['hit1']}/{nq['bm2564k']['scheduled']}.\n"
            f"- **Memorisation:** given the report and no history, Savant named {a['fixonly']['hit1']} of {n} and abstained on {a['fixonly']['abstain']}.\n"
            f"- **Culprit's position in the pool** (0 = oldest, 1 = newest): median {sorted(L[c]['pool_position'] for c in cases)[n // 2]:.2f}. The culprit is not systematically the newest commit, which is why \"latest 64k\" does poorly.")


def claims():
    a, p = A("dir"), P("dir", "bm2564k")["hit1"]
    pb = P("dir", "bm25256k")["hit1"]
    w, b, b2 = a["whole"], a["bm2564k"], a["bm25256k"]
    return (f"- **Claim.** Given a real user's regression report and every commit to the affected directory with full diffs (a median of {round(w['median_input_tokens'] / 1000):,}k tokens, up to {w['max_input_tokens'] / 1e6:.1f}M, in one request), "
            f"Savant names the commit that kernel developers recorded as the cause first in {w['hit1']} of {w['scheduled']} regressions ({pc(w['hit1'], w['scheduled'])}), and in its top three in {w['hit3']}.\n"
            f"- **Claim.** With the same prompt and report but only the 64k tokens BM25 selects, Savant gets {b['hit1']}/{b['scheduled']}. "
            f"Paired on the {P('dir', 'bm2564k')['n']} cases where both answered, the whole history is right where the 64k selection is wrong {p['wins']} times and the reverse {p['losses']} times (exact McNemar p = {p['mcnemar_p']}). "
            f"The gap is evidence coverage: the 64k selection did not contain the culprit in {b['truth_missing_answered']} of the {b['completed']} cases it answered.\n"
            f"- **Not claimed: that retrieval cannot catch up.** With four times the budget, BM25 top 256k plus Savant gets {b2['hit1']}/{b2['scheduled']}, a statistical tie "
            f"({pb['wins']} to {pb['losses']}, p = {pb['mcnemar_p']}), at {round(b2['mean_input_tokens'] / 1000)}k tokens instead of {round(w['mean_input_tokens'] / 1000)}k. "
            f"It still lacked the culprit in {b2['truth_missing_answered']} of the {b2['completed']} cases it answered. The whole history needs no retriever and no budget choice. Within the directory boundary, which this benchmark takes from the culprit, it contains the answer by construction.\n"
            f"- **Not claimed: causation.** The answer key is the culprit recorded by the kernel regression tracker. We did not build kernels or rerun any regression test. A prediction is a lead for a developer to confirm, and we claim no bisection steps saved.\n"
            f"- **Not claimed: a search-free real-world rate.** The directory that bounds each pool comes from the files the culprit touched. All methods share it, so comparisons between them are fair, but absolute rates are those of a user who already knows the affected directory.\n"
            f"- **Not claimed: long context always wins.** In the two comparison benchmarks, where search has strong signals (a one-line-per-commit list, or a fix that shares its words with its culprit), whole-history reading and 64k BM25 tie.")


def context_prose():
    C = A("dir", "every method answered")
    n = S("dir", "every method answered")["cases"]
    r, b, b2, w = C["recent64k"], C["bm2564k"], C["bm25256k"], C["whole"]
    m256 = A("dir", "BM25-256k input missed the culprit") if "BM25-256k input missed the culprit" in M["experiments"]["dir"]["strata"] else None
    extra = (f" In the {S('dir', 'BM25-256k input missed the culprit')['cases']} cases where even the 256k selection lacked the culprit, the whole history named it first in {m256['whole']['hit1']}."
             if m256 else "")
    return (f"On the {n} cases where all four answered, first-pick accuracy rises with the evidence the model can see: {r['hit1']} with the latest 64k, {b['hit1']} with BM25's 64k, "
            f"{b2['hit1']} with BM25's 256k and {w['hit1']} with the whole history. The culprit was in the input {r['truth_in_input']}, {b['truth_in_input']}, {b2['truth_in_input']} and {w['truth_in_input']} times. "
            f"Retrieval comes close to the whole-history result only at four times a 64k budget." + extra +
            f" The cost of reading everything is input size and latency: a mean of {round(w['mean_input_tokens'] / 1000)}k tokens and {round(w['mean_seconds'])} s, against {round(b2['mean_input_tokens'] / 1000)}k and {round(b2['mean_seconds'])} s.")


def headline_prose():
    a = A("dir")
    return (f"Search alone (BM25 with the report as the query) puts the culprit first {a['bm25-alone']['hit1']} times in {a['bm25-alone']['scheduled']}. Savant reading the whole history does it {a['whole']['hit1']} times, "
            f"and every pick names a real commit with a quote from its diff ({a['whole']['quote_verified']} of {a['whole']['quote_checked']} first-pick quotes found verbatim). "
            f"The primary benchmark is the one where the evidence is in the code. The two comparison benchmarks, where search has strong signals, show the long context tying a 64k search step rather than beating it. [RESULTS.md](RESULTS.md) has every table and the leakage audit.")


BLOCKS = {
    "claims": claims,
    "leak": leak,
    "context-prose": context_prose,
    "headline-prose": headline_prose,
    "headline": headline,
    "dir-arms": lambda: arm_table("dir", "all", (1, 3, 5)),
    "dir-paired": lambda: paired_table("dir"),
    "dir-context": context_table,
    "dir-strata": lambda: strata_table("dir", ["all", "bisect mentioned", "no bisect mentioned", "report quotes culprit code", "report does not quote culprit code",
                                               "BM25-64k input had the culprit", "BM25-64k input missed the culprit", "BM25-256k input missed the culprit"], ["whole", "bm25256k", "bm2564k", "recent64k", "bm25-alone"]),
    "range-arms": lambda: arm_table("range", "all", (1, 3, 5)),
    "range-paired": lambda: paired_table("range"),
    "range-strata": lambda: strata_table("range", ["all", "merge window", "rc to rc", "bisect mentioned", "no bisect mentioned", "BM25-64k input missed the culprit"], ["whole", "bm2564k", "bm25-alone"]),
    "fix-arms": lambda: arm_table("fix", "all", (1, 3)),
    "fix-paired": lambda: paired_table("fix"),
    "fix-strata": lambda: strata_table("fix", ["all", "add-only", "modify", "decoys"], ["whole", "bm2564k", "filehist64k", "blame-context", "blame-bszz", "fixonly"]),
}


def main():
    check = "--check" in sys.argv
    bad = []
    for f in ("README.md", "RESULTS.md"):
        p = ROOT / f
        text = p.read_text("utf8")

        def sub(m):
            name = m.group(1)
            return f"<!-- BEGIN:{name} -->\n{BLOCKS[name]()}\n<!-- END:{name} -->"

        new = re.sub(r"<!-- BEGIN:([\w-]+) -->.*?<!-- END:\1 -->", sub, text, flags=re.S)
        if new != text:
            bad.append(f)
            if not check:
                p.write_text(new, "utf8")
    if check:
        if bad:
            print("OUT OF DATE:", ", ".join(bad), "- run python sync_docs.py")
            sys.exit(1)
        print("OK: README.md and RESULTS.md tables match metrics.json")
    else:
        print("updated:", ", ".join(bad) or "nothing")


if __name__ == "__main__":
    main()
