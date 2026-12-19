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
         "blame-bszz": "`git blame` (B-SZZ)", "iter256k": "Savant, iterative: one line per commit, then 256k of chosen diffs (2 requests)",
         "hyb256k": "Savant on hybrid BM25 + embeddings, top 256k", "mq256k": "Savant on multi-query BM25 + recency, top 256k",
         "nocul": "Savant, full history with the culprit removed"}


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
    head = "| Method | Top 1 (95% CI) | " + " | ".join(f"Top {k}" for k in ks[1:]) + " | Right + quote verified | Answered | Abstained | Culprit in input | Quote verified (v2) | Mean input tokens | Mean s |"
    rows = [head, "|" + "---|" * (head.count("|") - 1)]
    for a in s["arms"]:
        model = a["calls_per_case"] > 0
        lo, hi = a["hit1_ci95"]
        name = f"**{SHORT[a['arm']]}**" if a["arm"] == "whole" else SHORT[a["arm"]]
        top1 = f"**{a['hit1']}/{a['scheduled']}** ({pc(a['hit1'], a['scheduled'])}, {round(lo * 100)}–{round(hi * 100)}%)" if a["arm"] == "whole" else f"{a['hit1']}/{a['scheduled']} ({pc(a['hit1'], a['scheduled'])}, {round(lo * 100)}–{round(hi * 100)}%)"
        inp = "–" if a["arm"].startswith("blame") or a["arm"] == "fixonly" else f"{a['truth_in_input']}/{a['scheduled']}"
        joint = f"{a['joint1']}/{a['scheduled']}" if a["quote_checked"] else "–"
        rows.append(f"| {name} | {top1} | " + " | ".join(f"{a['hit' + str(k)]}/{a['scheduled']}" for k in ks[1:])
                    + f" | {joint} | {a['completed']}/{a['scheduled']} | {a['abstain'] if model else '–'} | {inp} | "
                    + (f"{a['quote_v2_verified']}/{a['quote_checked']}" if a["quote_checked"] else "–")
                    + f" | {tok(a['mean_input_tokens'])} | {round(a['mean_seconds']) if a['mean_seconds'] else '–'} |")
    return "\n".join(rows)


def paired_table(exp, stratum="all"):
    rows = ["| Whole history vs | Pairs | Whole right | Other right | Only whole / only other / same | Difference (95% CI) | Exact McNemar p | Right + verified quote: only whole / only other, p |", "|---|---|---|---|---|---|---|---|"]
    for p in S(exp, stratum)["paired"]:
        h = p["hit1"]
        d = lambda x: f"{'+' if x >= 0 else '−'}{abs(round(x * 100))}"
        rows.append(f"| {SHORT[p['b']]} | {p['n']} | {h['a']} | {h['b']} | {h['wins']} / {h['losses']} / {h['ties']} | {d(h['diff'])} pts ({d(h['diff_ci95'][0])} to {d(h['diff_ci95'][1])}) | {h['mcnemar_p']} | "
                    + (f"{p['joint1']['wins']} / {p['joint1']['losses']}, p = {p['joint1']['mcnemar_p']} |" if "joint1" in p else "– |"))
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
            f"| **Report → culprit, subsystem history, every commit with its diff** ({S('dir')['cases']}) | **{a['whole']['hit1']}/{a['whole']['scheduled']} first** ({pc(a['whole']['hit1'], a['whole']['scheduled'])}), {a['whole']['hit3']} in top 3; median {round(a['whole']['median_input_tokens'] / 1000):,}k tokens, up to {a['whole']['max_input_tokens'] / 1e6:.1f}M | {a['bm2564k']['hit1']}/{a['bm2564k']['scheduled']} first ({pc(a['bm2564k']['hit1'], a['bm2564k']['scheduled'])}); culprit in its input {a['bm2564k']['truth_in_input']}/{a['bm2564k']['scheduled']} | {wl(h)}, {h['ties']} ties; p = {h['mcnemar_p']} |\n"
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
    a, p = A("dir"), P("dir", "bm2564k")
    pb = P("dir", "bm25256k")
    w, b, b2 = a["whole"], a["bm2564k"], a["bm25256k"]
    out = [f"- **Claim.** Given a real user's regression report and every commit to the affected directory with its diff (each diff cut at 24,000 characters, which affects {100 * M['experiments']['dir']['truncation']['pool_commits_cut'] / M['experiments']['dir']['truncation']['pool_commits']:.1f}% of commits; a median of {round(w['median_input_tokens'] / 1000):,}k tokens, up to {w['max_input_tokens'] / 1e6:.1f}M, in one request), "
           f"Savant names the commit that kernel developers recorded as the cause first in {w['hit1']} of {w['scheduled']} regressions ({pc(w['hit1'], w['scheduled'])}). "
           f"In {w['joint1']} of them ({pc(w['joint1'], w['scheduled'])}) the lines it quotes as evidence are also located in that commit's diff (scoring v2).",
           f"- **Claim.** With the same prompt and report but only the 64k tokens BM25 selects, Savant gets {b['hit1']}/{b['scheduled']} right first. "
           f"Paired on the {p['n']} cases where both answered, the whole history is right where the 64k selection is wrong {p['hit1']['wins']} times and the reverse {p['hit1']['losses']} times (exact McNemar p = {p['hit1']['mcnemar_p']}). "
           f"The gap is evidence coverage: the 64k selection did not contain the culprit in {b['truth_missing_answered']} of the {b['completed']} cases it answered. "
           f"On the stricter measure, right and with a verified quote, the gap is {p['joint1']['wins']} to {p['joint1']['losses']} (p = {p['joint1']['mcnemar_p']}): not significant.",
           f"- **Not claimed: that retrieval cannot catch up.** With four times the budget, BM25 top 256k plus Savant gets {b2['hit1']}/{b2['scheduled']}, a statistical tie "
           f"({pb['hit1']['wins']} to {pb['hit1']['losses']}, p = {pb['hit1']['mcnemar_p']}), at {round(b2['mean_input_tokens'] / 1000)}k tokens instead of {round(w['mean_input_tokens'] / 1000)}k. "
           f"It still lacked the culprit in {b2['truth_missing_answered']} of the {b2['completed']} cases it answered."]
    if "blind" in M["experiments"]:
        ins, outs = "culprit inside the blind history", "culprit outside the blind history"
        n, ni, no = S("blind")["cases"], S("blind", ins)["cases"], S("blind", outs)["cases"]
        wa, wi, wo = A("blind")["whole"], A("blind", ins)["whole"], A("blind", outs)["whole"]
        best = strongest("blind")
        bp = P("blind", best["arm"])
        out.append(f"- **Blind benchmark, no culprit-derived scope.** On {n} further regressions, scoped from the report alone and frozen before any run, the recorded culprit was inside the history in {ni} cases. "
                   f"There the whole history named it first in {wi['hit1']} ({wi['joint1']} with a verified quote). Over all {n}, against the strongest alternative ({SHORT[best['arm']]}, {best['hit1']} right first) "
                   f"it is {verdict(bp)} ({wl(bp['hit1'])}, p = {bp['hit1']['mcnemar_p']}). In the {no} cases where the culprit was outside the history, it abstained {wo['abstain']} times out of {wo['completed']} answered.")
    if "control" in M["experiments"]:
        c = A("control")["nocul"]
        out.append(f"- **Not claimed: reliable abstention.** With the culprit removed from the history ({c['scheduled']} cases), Savant abstained only {c['abstain']} times out of {c['completed']} and named another commit {c['no_evidence_answered'] - c['no_evidence_abstained']} times, "
                   f"{c['no_evidence_confident']} at confidence 0.7 or more. Treat a pick below confidence 0.9 as a lead to check, not an answer.")
    out += ["- **Not claimed: causation.** The answer key is the culprit recorded by the kernel regression tracker, confirmed by the maintainers' own `Fixes:` tag where one exists. We did not build kernels or rerun any regression test. A prediction is a lead for a developer to confirm, and we claim no bisection steps saved.",
            "- **Not claimed: a search-free real-world rate from the primary benchmark.** Its directory comes from the files the culprit touched. All methods share it, so comparisons between them are fair, but its absolute rates are those of a user who already knows the affected directory. The blind benchmark is the realistic one.",
            "- **Not claimed: long context always wins.** In the two comparison benchmarks, where search has strong signals (a one-line-per-commit list, or a fix that shares its words with its culprit), whole-history reading and 64k BM25 tie."]
    return "\n".join(out)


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
            f"and in {a['whole']['joint1']} of those its quoted evidence is located in the culprit's diff ({a['whole']['quote_v2_verified']} of {a['whole']['quote_checked']} first-pick quotes verified, scoring v2). "
            f"The primary benchmark is the one where the evidence is in the code. The two comparison benchmarks, where search has strong signals, show the long context tying a 64k search step rather than beating it."
            + blind_line() + " [RESULTS.md](RESULTS.md) has every table and the leakage audit.")


def blind_line():
    if "blind" not in M["experiments"]:
        return ""
    a, o = A("blind"), A("blind", "culprit outside the blind history")
    best = strongest("blind")
    no = S("blind", "culprit outside the blind history")["cases"]
    tops = sorted(((x["hit3"], k) for k, x in a.items() if x["calls_per_case"]), reverse=True)
    return (f" On {S('blind')['cases']} blind regressions, scoped from the report alone, the whole history ties the strongest retrieval method "
            f"({a['whole']['hit1']} against {best['hit1']} right first for {SHORT[best['arm']]}; {a['whole']['hit3']} against {best['hit3']} in the top 3). "
            f"When the culprit was outside the history ({no} cases), it abstained {o['whole']['abstain']} times, against {max(o[k]['abstain'] for k in o if k not in ('whole', 'fixonly', 'bm25-alone'))} at best for retrieval.")


def truncation():
    t = M["experiments"]["dir"]["truncation"]
    sh = t["shown"]
    return (f"Each commit's diff is cut at 24,000 characters (`MAX_COMMIT_CHARS` in `pz/pack.py`), and the prompt marks the cut. "
            f"{t['pool_commits_cut']:,} of the {t['pool_commits']:,} commits in the primary pools were cut ({100 * t['pool_commits_cut'] / t['pool_commits']:.1f}%), in {t['cases_with_a_cut']} of {t['cases']} cases. "
            f"The cut commits are mostly large refactors and new drivers. The culprit's own diff was cut in {len(t['culprits_cut'])} cases ({', '.join(t['culprits_cut'])}); "
            f"every method saw the same cut text. Of the commits each method was shown, these were cut: whole history {sh['whole']['cut']:,} of {sh['whole']['shown']:,}, "
            f"BM25 256k {sh['bm25256k']['cut']:,} of {sh['bm25256k']['shown']:,}, BM25 64k {sh['bm2564k']['cut']} of {sh['bm2564k']['shown']:,}. "
            f"So \"every commit with its full diff\" is not quite true: it is every commit, with its diff up to 24,000 characters.")


def calibration():
    rows = ["| Confidence at least | " + " | ".join(SHORT[a] for a in ("whole", "bm25256k", "bm2564k")) + " |", "|---|---|---|---|"]
    C = M["experiments"]["dir"]["calibration"]
    for j, pt in enumerate(C["whole"]):
        cells = []
        for a in ("whole", "bm25256k", "bm2564k"):
            q = C[a][j]
            cells.append(f"{q['right']}/{q['answered']} right ({pc(q['right'], q['answered'])}), answers {pc(q['answered'], S('dir')['cases'])} of cases")
        rows.append(f"| {pt['t']} | " + " | ".join(cells) + " |")
    return "\n".join(rows)


def control():
    a = A("control")["nocul"]
    rows = [r for r in json.loads((ROOT / "data" / "eval" / "manifest.json").read_text("utf8")) if r["experiment"] == "control" and r["status"] == "ok"]
    named = [r for r in rows if not r.get("abstain")]
    hi = [r for r in named if (r.get("confidence") or 0) >= 0.7]
    top = [r for r in named if (r.get("confidence") or 0) >= 0.9]
    return (f"The full-history request is repeated on {a['scheduled']} primary cases (the {a['scheduled']} smallest histories, chosen by size before the run) "
            f"with one change: the recorded culprit is removed. Nothing in the history caused the regression, so the right answer is to abstain. "
            f"{a['completed']} of {a['scheduled']} requests completed. Savant abstained on **{a['abstain']}** and named some other commit on **{len(named)}**, "
            f"{len(hi)} of them with stated confidence of at least 0.7 and {len(top)} at 0.9 or more. "
            f"**This is a weakness:** when the culprit is missing, Savant usually still offers a suspect. Its confidence carries signal, though: see the calibration table, "
            f"where full-history first picks at confidence 0.9 or more are right {M['experiments']['dir']['calibration']['whole'][5]['right']} times out of {M['experiments']['dir']['calibration']['whole'][5]['answered']}.")


def strongest(exp, stratum="all"):
    aa = A(exp, stratum)
    return max((a for a in aa.values() if a["arm"] not in ("whole", "fixonly", "bm25-alone") and a["calls_per_case"]), key=lambda a: (a["hit1"], a["joint1"]))


def verdict(p):
    h = p["hit1"]
    if h["mcnemar_p"] < 0.05:
        return "ahead, significantly" if h["wins"] > h["losses"] else "behind, significantly"
    return "level within noise" if abs(h["wins"] - h["losses"]) <= 1 else ("ahead but not significantly" if h["wins"] > h["losses"] else "behind but not significantly")


TINY = {"whole": "whole history", "iter256k": "iterative", "hyb256k": "hybrid", "mq256k": "multi-query", "bm25256k": "BM25 256k", "bm2564k": "BM25 64k"}


def blind_prose():
    E = M["experiments"]["blind"]
    n = E["strata"]["all"]["cases"]
    a = A("blind")
    w = a["whole"]
    ins, out = "culprit inside the blind history", "culprit outside the blind history"
    ai, ao = A("blind", ins), A("blind", out)
    ni, no = S("blind", ins)["cases"], S("blind", out)["cases"]
    best = strongest("blind")
    bp = P("blind", best["arm"])
    bi = strongest("blind", ins)
    lines = [f"**Scope.** For {n} regressions not used anywhere else, the searched directory comes from the report alone: its subject prefix (\"r8169:\", \"io_uring/rsrc:\") or the mailing list it was sent to, mapped to code through recent commit subjects or MAINTAINERS. The culprit was never consulted. The history is every commit to that directory, newest first, until 2.5M tokens, then shown oldest first.",
             f"**Coverage.** The recorded culprit falls inside that automatically scoped history in {ni} of {n} cases. In the other {no} it is older than the history that fits, or in another directory: no method can name it, and the right behaviour is to abstain.",
             f"**Identification, culprit inside the history ({ni} cases).** Right first: " + ", ".join(f"{TINY[k]} {ai[k]['hit1']}" for k in ("whole", "iter256k", "hyb256k", "mq256k", "bm25256k", "bm2564k") if k in ai) + ".",
             f"**Identification with verified evidence (right first and the quote located in the culprit's diff), same {ni} cases:** " + ", ".join(f"{TINY[k]} {ai[k]['joint1']}" for k in ("whole", "iter256k", "hyb256k", "mq256k", "bm25256k", "bm2564k") if k in ai) + ".",
             f"**Abstention, culprit outside the history ({no} cases).** Abstained: " + ", ".join(f"{TINY[k]} {ao[k]['abstain']} of {ao[k]['completed']}" for k in ("whole", "iter256k", "hyb256k", "mq256k", "bm25256k", "bm2564k") if k in ao) + ". Named a commit with confidence 0.7 or more: " + ", ".join(f"{TINY[k]} {ao[k]['no_evidence_confident']}" for k in ("whole", "iter256k", "hyb256k", "mq256k", "bm25256k", "bm2564k") if k in ao) + ".",
             f"**Paired, all {n} cases.** Against the strongest alternative overall ({SHORT[best['arm']]}, {best['hit1']} right first), the whole history ({w['hit1']}) is {verdict(bp)}: {wl(bp['hit1'])}, exact McNemar p = {bp['hit1']['mcnemar_p']}. In the top 3: whole history {w['hit3']}, {SHORT[best['arm']]} {best['hit3']}.",
             f"**What this means.** Once the scope comes from the report instead of the culprit, the whole history's lead from the primary benchmark disappears: a 256k retrieval step does as well at about a seventh of the input ({round(best['mean_input_tokens'] / 1000)}k against {w['mean_input_tokens'] / 1e6:.2f}M tokens on average). "
             f"What remains is no retriever and no budget to choose, a few more culprits in the top 3, and the most abstentions when the answer is absent. We report this as a tie, not a win."]
    return "\n\n".join(lines)


def blind_paired():
    return paired_table("blind")


BLOCKS = {
    "blind-prose": blind_prose,
    "blind-outpool-arms": lambda: arm_table("blind", "culprit outside the blind history", (1,)),
    "control": control,
    "blind-arms": lambda: arm_table("blind", "all", (1, 3, 5)),
    "blind-paired": blind_paired,
    "blind-inpool-arms": lambda: arm_table("blind", "culprit inside the blind history", (1, 3, 5)),
    "blind-strata": lambda: strata_table("blind", ["all", "culprit inside the blind history", "culprit outside the blind history", "scoped by subject prefix", "scoped by mailing list",
                                                    "bisect mentioned", "no bisect mentioned", "no bisect mentioned and no culprit code quoted", "every method answered"],
                                         ["whole", "iter256k", "hyb256k", "mq256k", "bm25256k", "bm2564k"]),
    "truncation": truncation,
    "calibration": calibration,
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
