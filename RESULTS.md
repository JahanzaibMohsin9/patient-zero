# Patient Zero: results

Every number in this file is generated from [`data/eval/metrics.json`](data/eval/metrics.json) by `sync_docs.py`. `evaluate.py` computes that file offline from the saved responses in [`data/runs/`](data/runs). To check it yourself:

```sh
python evaluate.py --check   # recompute every metric from the saved responses: no key, no network, standard library only
python sync_docs.py --check  # confirm that the tables below match those metrics
```

All model calls are to `subq-savant-1.4` with `reasoning_effort: high`, a JSON-schema response format and at most 48,000 output tokens; the API fixes temperature at 1. Each case and method is one request. A retry after a rate limit or network error resends the identical request, and the SHA-256 of that request is in the manifest. The case-level manifest has one row per scheduled case and method: [`docs/eval/manifest.csv`](docs/eval/manifest.csv) (also as JSON).

## What we claim, and what we do not

<!-- BEGIN:claims -->
- **Claim.** Given a real user's regression report and every commit to the affected directory with full diffs (a median of 595k tokens, up to 2.7M, in one request), Savant names the commit that kernel developers recorded as the cause first in 51 of 69 regressions (74%), and in its top three in 56.
- **Claim.** With the same prompt and report but only the 64k tokens BM25 selects, Savant gets 43/69. Paired on the 67 cases where both answered, the whole history is right where the 64k selection is wrong 12 times and the reverse 3 times (exact McNemar p = 0.0352). The gap is evidence coverage: the 64k selection did not contain the culprit in 20 of the 69 cases it answered.
- **Not claimed: that retrieval cannot catch up.** With four times the budget, BM25 top 256k plus Savant gets 49/69, a statistical tie (5 to 2, p = 0.4531), at 272k tokens instead of 938k. It still lacked the culprit in 6 of the 67 cases it answered. The whole history needs no retriever and no budget choice. Within the directory boundary, which this benchmark takes from the culprit, it contains the answer by construction.
- **Not claimed: causation.** The answer key is the culprit recorded by the kernel regression tracker. We did not build kernels or rerun any regression test. A prediction is a lead for a developer to confirm, and we claim no bisection steps saved.
- **Not claimed: a search-free real-world rate.** The directory that bounds each pool comes from the files the culprit touched. All methods share it, so comparisons between them are fair, but absolute rates are those of a user who already knows the affected directory.
- **Not claimed: long context always wins.** In the two comparison benchmarks, where search has strong signals (a one-line-per-commit list, or a fix that shares its words with its culprit), whole-history reading and 64k BM25 tie.
<!-- END:claims -->

## Headline

<!-- BEGIN:headline -->
| Benchmark (cases) | Savant, whole history in one request | Savant on BM25 top 64k | Paired, whole vs 64k |
|---|---|---|---|
| **Report → culprit, subsystem history with full diffs** (69) | **51/69 first** (74%), 56 in top 3; median 595k tokens, up to 2.7M | 43/69 first (62%); culprit in its input 49/69 | 12 wins, 3 losses, 52 ties; p = 0.0352 |
| Report → culprit, release range, one line per commit (67) | 46/67 first | 48/67 first | 2 wins, 4 losses; p = 0.6875 |
| Fix → introducing commit, `Fixes:` tag hidden (84) | 74/84 first | 74/84 first | 1 win, 1 loss; p = 1.0 |

Where the 64k selection left the culprit out (20 of 69 regressions), the whole history still named it first in 12 of 19. Given the report alone, with no history, Savant named 0 of 69. `git blame` heuristics get 49/84 on the fix task, and BM25 alone gets 19/69 on the primary benchmark.
<!-- END:headline -->

## Primary benchmark: report → culprit in the subsystem's full history

### Cases

1. **Answer keys from outside.** [regzbot](https://linux-regtracking.leemhuis.info/regzbot/resolved/) is the kernel regression tracker. We saved its "resolved" page and parsed 2,301 regressions (`regz/parse_regzbot.py`). Of these, 650 have a culprit commit, a link to the first report and a fix. The culprits were recorded by kernel developers, usually after a bisection. We labelled nothing.
2. **Selection by rule, before any model run** (`regz/build_regz.py --limit 70 --min-pool 150 --max-pool 2200`). Going from the most recent backwards, a regression was dropped when:
   - its first linked message is a patch rather than a report (126);
   - the cleaned report still contains the culprit's subject line (55);
   - the directory history exceeds 2,200 commits (41);
   - the culprit was committed after the report (10);
   - the report is under 200 characters after cleaning (5);
   - the report could not be fetched or was empty (2).

   This yielded 70 cases. One more, RG-A6E27E, was excluded after building because its "report" is regzbot's own housekeeping thread ("Thread for updating minor properties of tracked regressions"). It is excluded from every benchmark and for every method, which leaves 69.
3. **Blinding.** Reports are fetched raw from lore.kernel.org. Quoted text, bisect logs, trailers, commit hashes and quoted commit subjects are removed, and any SHA becomes `<a commit>`. Email addresses are removed on the page.
4. **Candidate pool.** Every non-merge commit to one directory from 2024-08-01 until the report was sent, oldest first, each with its full diff limited to that directory. The directory is the common directory of the culprit's files, widened until it holds at least 150 commits. **This is the place where knowledge of the answer enters the setup** (see the claims above). The pool ends at the report, so the fix is never a candidate. Each commit gets a random id (`C4821`) seeded by the case id, so ids carry neither order nor SHA.
5. **Methods.** All model methods get the same instructions and the same report, and only the history differs:
   - `whole`: every commit in the pool;
   - `bm25256k` and `bm2564k`: the commits that BM25 ranks highest with the report as the query, filled up to 256k or 64k tokens and shown in date order;
   - `recent64k`: the newest commits, up to 64k tokens;
   - `fixonly`: the report and no history at all, as a memorisation check.

   `bm25-alone` is the BM25 ranking with no model. Savant returns up to five ranked ids, each with a verbatim quote from that commit's diff and an explanation, or it abstains.

### Scoring

- A method is right at k when the recorded culprit is among its first k ids. The match must be exact.
- A request that failed (`meta.error`, an empty response or unparseable JSON) is a miss in the totals and is left out of the paired tests. The "Answered" column counts the requests that returned an answer.
- **Culprit in input:** whether the culprit was among the commits the method was given.
- **Quote verified:** every line of the first pick's quote appears in that commit as it was shown. A literal `\t` counts as a tab, and a line that is only `...` is skipped. An empty quote fails. The same rule applies to every method.
- Confidence intervals are Wilson 95%. Paired tests are exact two-sided McNemar tests on the discordant pairs, and the interval for the difference comes from 10,000 seeded paired bootstrap resamples.

### Results

<!-- BEGIN:dir-arms -->
| Method | Top 1 (95% CI) | Top 3 | Top 5 | Answered | Abstained | Culprit in input | Quote verified | Mean input tokens | Mean s |
|---|---|---|---|---|---|---|---|---|---|
| **Savant, whole history (1 request)** | **51/69** (74%, 62–83%) | 56/69 | 56/69 | 67/69 | 2 | 69/69 | 55/65 | 937,980 | 209 |
| Savant on BM25 top 256k tokens | 49/69 (71%, 59–80%) | 53/69 | 53/69 | 67/69 | 3 | 61/69 | 57/64 | 272,068 | 160 |
| Savant on BM25 top 64k tokens | 43/69 (62%, 50–73%) | 45/69 | 45/69 | 69/69 | 5 | 49/69 | 60/64 | 74,123 | 159 |
| Savant on the most recent 64k tokens | 25/69 (36%, 26–48%) | 26/69 | 26/69 | 68/69 | 24 | 27/69 | 39/46 | 74,330 | 153 |
| Savant, no history (memory check) | 0/69 (0%, 0–5%) | 0/69 | 0/69 | 69/69 | 69 | – | – | 1,393 | 6 |
| BM25 ranking alone, no model | 19/69 (28%, 18–39%) | 31/69 | 34/69 | 69/69 | – | 69/69 | – | 0 | – |
<!-- END:dir-arms -->

Paired, on the cases where both methods answered:

<!-- BEGIN:dir-paired -->
| Whole history vs | Pairs | Whole right | Other right | Only whole / only other / same | Difference (95% CI) | Exact McNemar p |
|---|---|---|---|---|---|---|
| Savant on BM25 top 256k tokens | 65 | 50 | 47 | 5 / 2 / 58 | +5 pts (−3 to +12) | 0.4531 |
| Savant on BM25 top 64k tokens | 67 | 51 | 42 | 12 / 3 / 52 | +13 pts (+3 to +25) | 0.0352 |
| Savant on the most recent 64k tokens | 66 | 50 | 25 | 26 / 1 / 39 | +38 pts (+26 to +50) | 0.0 |
| Savant, no history (memory check) | 67 | 51 | 0 | 51 / 0 / 16 | +76 pts (+66 to +87) | 0.0 |
| BM25 ranking alone, no model | 67 | 51 | 19 | 34 / 2 / 31 | +48 pts (+34 to +61) | 0.0 |
<!-- END:dir-paired -->

### Context size

The same cases with less input. Each row is one request per case, restricted to the cases where every method answered, so the rows are directly comparable:

<!-- BEGIN:dir-context -->
| Input (64 cases where every method answered) | Culprit in input | Top 1 | Top 3 | Mean input tokens | Mean latency, s | Calls per case |
|---|---|---|---|---|---|---|
| Savant on the most recent 64k tokens | 26/64 | 24/64 | 25/64 | 74,261 | 140 | 1 |
| Savant on BM25 top 64k tokens | 47/64 | 41/64 | 43/64 | 74,099 | 146 | 1 |
| Savant on BM25 top 256k tokens | 58/64 | 46/64 | 50/64 | 272,438 | 159 | 1 |
| Savant, whole history (1 request) | 64/64 | 49/64 | 54/64 | 928,380 | 195 | 1 |
<!-- END:dir-context -->

<!-- BEGIN:context-prose -->
On the 64 cases where all four answered, first-pick accuracy rises with the evidence the model can see: 24 with the latest 64k, 41 with BM25's 64k, 46 with BM25's 256k and 49 with the whole history. The culprit was in the input 26, 47, 58 and 64 times. Retrieval comes close to the whole-history result only at four times a 64k budget. In the 6 cases where even the 256k selection lacked the culprit, the whole history named it first in 2. The cost of reading everything is input size and latency: a mean of 928k tokens and 195 s, against 272k and 159 s.
<!-- END:context-prose -->

### Subsets

First-pick hits by subset. "Report quotes culprit code" means that at least one changed line of 25 or more characters from the culprit's diff, often an error message or a Kconfig option, appears in the report. "Bisect mentioned" means that the reporter had bisected; the bisect log itself was removed.

<!-- BEGIN:dir-strata -->
| Subset | Cases | Savant, whole history (1 request) | Savant on BM25 top 256k tokens | Savant on BM25 top 64k tokens | Savant on the most recent 64k tokens | BM25 ranking alone, no model |
|---|---|---|---|---|---|---|
| all | 69 | 51/69 | 49/69 | 43/69 | 25/69 | 19/69 |
| bisect mentioned | 23 | 17/23 | 14/23 | 11/23 | 5/23 | 6/23 |
| no bisect mentioned | 46 | 34/46 | 35/46 | 32/46 | 20/46 | 13/46 |
| report quotes culprit code | 9 | 9/9 | 9/9 | 9/9 | 6/9 | 6/9 |
| report does not quote culprit code | 60 | 42/60 | 40/60 | 34/60 | 19/60 | 13/60 |
| BM25-64k input had the culprit | 49 | 39/49 | 42/49 | 43/49 | 19/49 | 19/49 |
| BM25-64k input missed the culprit | 20 | 12/20 | 7/20 | 0/20 | 6/20 | 0/20 |
| BM25-256k input missed the culprit | 6 | 2/6 | 0/6 | 0/6 | 1/6 | 0/6 |
<!-- END:dir-strata -->

### Leakage audit

Computed by `prepare_evidence.py` into [`data/evidence/leak_audit.json`](data/evidence/leak_audit.json):

<!-- BEGIN:leak -->
- **Culprit's subject in the report:** 0 of 69. Reports that named it were dropped while building.
- **Culprit's SHA in the report:** 0 of 69.
- **Culprit committed before the report:** 69 of 69. The pool ends at the report, so the fix is never a candidate.
- **Report quotes a changed line of the culprit's diff:** 9 of 69. This is usually an error string or a config option the culprit added. These cases stay in, because real reports contain such strings, and they are reported as a subset: whole history 9/9 on them and 42/60 on the rest; BM25 64k 9/9 and 34/60.
- **Memorisation:** given the report and no history, Savant named 0 of 69 and abstained on 69.
- **Culprit's position in the pool** (0 = oldest, 1 = newest): median 0.84. The culprit is not systematically the newest commit, which is why "latest 64k" does poorly.
<!-- END:leak -->

## Comparison benchmark: report → culprit, whole release range, one line per commit

Same regressions, same reports. Ids are `RB-` with the same suffix as the `RG-` ids. The candidates are every non-merge commit between the last good and the first bad tag: 11,404 to 16,418 for a merge window, 159 to 647 between two `-rc` tags. Each commit is one line: random id, date, subject, files and the first sentence of its message. The first tag that contains the culprit is "bad", and the previous final release (for a merge-window culprit) or the previous `-rc` is "good". Like the directory in the primary benchmark, the range is derived from the culprit. RB-A6E27E is excluded by the same rule.

<!-- BEGIN:range-arms -->
| Method | Top 1 (95% CI) | Top 3 | Top 5 | Answered | Abstained | Culprit in input | Quote verified | Mean input tokens | Mean s |
|---|---|---|---|---|---|---|---|---|---|
| **Savant, whole history (1 request)** | **46/67** (69%, 57–78%) | 56/67 | 57/67 | 67/67 | 0 | 67/67 | 67/67 | 842,574 | 119 |
| Savant on BM25 top 64k tokens | 48/67 (72%, 60–81%) | 55/67 | 56/67 | 67/67 | 0 | 63/67 | 67/67 | 63,106 | 59 |
| BM25 ranking alone, no model | 23/67 (34%, 24–46%) | 39/67 | 43/67 | 67/67 | – | 67/67 | – | 0 | – |
<!-- END:range-arms -->

<!-- BEGIN:range-paired -->
| Whole history vs | Pairs | Whole right | Other right | Only whole / only other / same | Difference (95% CI) | Exact McNemar p |
|---|---|---|---|---|---|---|
| Savant on BM25 top 64k tokens | 67 | 46 | 48 | 2 / 4 / 61 | −3 pts (−10 to +4) | 0.6875 |
| BM25 ranking alone, no model | 67 | 46 | 23 | 25 / 2 / 40 | +34 pts (+22 to +48) | 0.0 |
<!-- END:range-paired -->

<!-- BEGIN:range-strata -->
| Subset | Cases | Savant, whole history (1 request) | Savant on BM25 top 64k tokens | BM25 ranking alone, no model |
|---|---|---|---|---|
| all | 67 | 46/67 | 48/67 | 23/67 |
| merge window | 52 | 31/52 | 33/52 | 17/52 |
| rc to rc | 15 | 15/15 | 15/15 | 6/15 |
| bisect mentioned | 23 | 16/23 | 17/23 | 7/23 |
| no bisect mentioned | 44 | 30/44 | 31/44 | 16/44 |
| BM25-64k input missed the culprit | 4 | 0/4 | 0/4 | 0/4 |
<!-- END:range-strata -->

When each commit is reduced to one line, a 64k BM25 selection still holds the culprit in most cases, and Savant reading that selection does as well as reading all of it. Both are far ahead of BM25 alone. Read with the primary benchmark, this shows where the long context pays off: when the evidence is in the code, which a one-line summary removes and a small budget cannot hold.

This benchmark asks a different question about the same regressions as the primary one. The two are never pooled or counted as independent evidence.

## Comparison benchmark: fix → commit that introduced the bug

Kernel developers end most fixes with `Fixes: <sha> ("subject")`. That tag decides which stable kernels get the backport, and 20,721 of the 21,352 kernel CVE records take their affected range from it (counted from vulns.git by `cve_scan.py`). `build_cases.py` drew 84 fixes merged from 2026-07-01 to 2026-12-18, 12 from each of fs/smb/server, fs/smb/client, io_uring, net/mptcp, net/sched, fs/ext4 and net/netfilter, whose `Fixes:` target falls inside the history window. It also drew 21 decoys whose target is older than the window, where the right answer is to abstain. Each fix is blinded: trailers are removed, and commit hashes and quoted subjects are replaced. The history is every commit to the subsystem since 2024-08-01, with full diffs.

<!-- BEGIN:fix-arms -->
| Method | Top 1 (95% CI) | Top 3 | Answered | Abstained | Culprit in input | Quote verified | Mean input tokens | Mean s |
|---|---|---|---|---|---|---|---|---|
| **Savant, whole history (1 request)** | **74/84** (88%, 80–93%) | 78/84 | 84/84 | 1 | 84/84 | 77/83 | 815,659 | 89 |
| Savant on BM25 top 64k tokens | 74/84 (88%, 80–93%) | 78/84 | 84/84 | 1 | 80/84 | 76/83 | 73,453 | 83 |
| Savant on `git log` of the fixed files (64k) | 57/84 (68%, 57–77%) | 59/84 | 84/84 | 15 | 59/84 | 66/69 | 57,291 | 114 |
| Savant, no history (memory check) | 0/84 (0%, 0–4%) | 0/84 | 84/84 | 84 | – | – | 1,003 | 15 |
| `git blame` + neighbouring lines | 49/84 (58%, 48–68%) | 52/84 | 84/84 | – | – | – | 0 | – |
| `git blame` (B-SZZ) | 42/84 (50%, 40–60%) | 45/84 | 84/84 | – | – | – | 0 | – |
<!-- END:fix-arms -->

<!-- BEGIN:fix-paired -->
| Whole history vs | Pairs | Whole right | Other right | Only whole / only other / same | Difference (95% CI) | Exact McNemar p |
|---|---|---|---|---|---|---|
| Savant on BM25 top 64k tokens | 84 | 74 | 74 | 1 / 1 / 82 | +0 pts (−4 to +4) | 1.0 |
| Savant on `git log` of the fixed files (64k) | 84 | 74 | 57 | 18 / 1 / 65 | +20 pts (+11 to +30) | 0.0001 |
| Savant, no history (memory check) | 84 | 74 | 0 | 74 / 0 / 10 | +88 pts (+81 to +95) | 0.0 |
| `git blame` + neighbouring lines | 84 | 74 | 49 | 26 / 1 / 57 | +30 pts (+20 to +40) | 0.0 |
| `git blame` (B-SZZ) | 84 | 74 | 42 | 33 / 1 / 50 | +38 pts (+27 to +49) | 0.0 |
<!-- END:fix-paired -->

<!-- BEGIN:fix-strata -->
| Subset | Cases | Savant, whole history (1 request) | Savant on BM25 top 64k tokens | Savant on `git log` of the fixed files (64k) | `git blame` + neighbouring lines | `git blame` (B-SZZ) | Savant, no history (memory check) |
|---|---|---|---|---|---|---|---|
| all | 84 | 74/84 | 74/84 | 57/84 | 49/84 | 42/84 | 0/84 |
| add-only | 17 | 15/17 | 16/17 | 13/17 | 5/17 | 0/17 | 0/17 |
| modify | 67 | 59/67 | 58/67 | 44/67 | 44/67 | 42/67 | 0/67 |
| decoys | 21 | 14/21 | 14/21 | 17/21 | 9/21 | 13/21 | 21/21 |
<!-- END:fix-strata -->

A fix shares its identifiers with the code it repairs, so BM25 rarely loses the culprit: across all 289 eligible fixes, it fell outside BM25's 64k selection only 8 times (`search_hard.py`). Whole-history reading and 64k search tie. Both beat `git blame` heuristics, which have nothing to point at when a fix only adds code ("add-only").

## Reproducing

Offline, from this repository alone:

```sh
python evaluate.py --check    # recompute data/eval/metrics.json from data/runs + data/evidence
python sync_docs.py --check   # confirm the tables in README.md and RESULTS.md
```

`data/evidence/` is frozen from the kernel clone by `prepare_evidence.py`. It holds the exact text of every commit any method named, plus each culprit, which the quote check reads; the BM25-alone rankings; and the leakage audit. Re-running the model needs `SUBQ_API_KEY` and a kernel clone. The commands are in the README.

## Limitations

- **One run per case and method.** The API fixes temperature at 1, so there is no variance estimate across runs. Paired tests treat cases as the unit.
- **The scope comes from the culprit.** The directory (primary) and the tag range (release benchmark) are derived from the culprit. This favours none of the methods, but it makes every absolute rate optimistic.
- **Case selection.** Cases are the most recent regzbot entries that have a fetchable first report and a directory history of at most 2,200 commits, from July 2025 to November 2026. They are not a random sample of all kernel regressions.
- **Failed requests.** The requests that returned no answer were all network failures (server disconnects or read timeouts on very large requests). Each was retried, and a case that still failed is counted as a miss in the totals and listed in the manifest. A retry overwrote the earlier error record; every attempt is in `data/run_*.log`.
- **Overlap.** The primary and release-range benchmarks use the same regressions. We report them separately and never pool them.
- **Kernel only.** One model, one code base.
