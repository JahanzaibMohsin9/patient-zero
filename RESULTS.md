# Patient Zero: results

Every number in this file is generated from [`data/eval/metrics.json`](data/eval/metrics.json) by `sync_docs.py`. `evaluate.py` computes that file offline from the saved responses in [`data/runs/`](data/runs). To check it yourself:

```sh
python evaluate.py --check   # recompute every metric from the saved responses: no key, no network, standard library only
python sync_docs.py --check  # confirm that the tables below match those metrics
```

All model calls are to `subq-savant-1.4` with `reasoning_effort: high`, a JSON-schema response format and at most 48,000 output tokens; the API fixes temperature at 1. Each case and method is one request. A retry after a rate limit or network error resends the identical request, and the SHA-256 of that request is in the manifest. The case-level manifest has one row per scheduled case and method: [`docs/eval/manifest.csv`](docs/eval/manifest.csv) (also as JSON).

## What we claim, and what we do not

<!-- BEGIN:claims -->
- **Claim.** Given a real user's regression report and every commit to the affected directory with its diff (each diff cut at 24,000 characters, which affects 1.8% of commits; a median of 595k tokens, up to 2.7M, in one request), Savant names the commit that kernel developers recorded as the cause first in 51 of 69 regressions (74%). In 45 of them (65%) the lines it quotes as evidence are also located in that commit's diff (scoring v2).
- **Claim.** With the same prompt and report but only the 64k tokens BM25 selects, Savant gets 43/69 right first. Paired on the 67 cases where both answered, the whole history is right where the 64k selection is wrong 12 times and the reverse 3 times (exact McNemar p = 0.0352). The gap is evidence coverage: the 64k selection did not contain the culprit in 20 of the 69 cases it answered. On the stricter measure, right and with a verified quote, the gap is 10 to 5 (p = 0.3018): not significant.
- **Not claimed: that retrieval cannot catch up.** With four times the budget, BM25 top 256k plus Savant gets 49/69, a statistical tie (6 to 2, p = 0.2891), at 272k tokens instead of 938k. It still lacked the culprit in 7 of the 68 cases it answered.
- **Blind benchmark, no culprit-derived scope.** On 37 further regressions, scoped from the report alone and frozen before any run, the recorded culprit was inside the history in 22 cases. There the whole history named it first in 15 (13 with a verified quote). Over all 37, against the strongest alternative (Savant on BM25 top 256k tokens, 15 right first) it is level within noise (1 win, 1 loss, p = 1.0). In the 15 cases where the culprit was outside the history, it abstained 13 times out of 15 answered.
- **Not claimed: reliable abstention.** With the culprit removed from the history (20 cases), Savant abstained only 5 times out of 19 and named another commit 14 times, 7 at confidence 0.7 or more. Treat a pick below confidence 0.9 as a lead to check, not an answer.
- **Not claimed: causation.** The answer key is the culprit recorded by the kernel regression tracker, confirmed by the maintainers' own `Fixes:` tag where one exists. We did not build kernels or rerun any regression test. A prediction is a lead for a developer to confirm, and we claim no bisection steps saved.
- **Not claimed: a search-free real-world rate from the primary benchmark.** Its directory comes from the files the culprit touched. All methods share it, so comparisons between them are fair, but its absolute rates are those of a user who already knows the affected directory. The blind benchmark is the realistic one.
- **Not claimed: long context always wins.** In the two comparison benchmarks, where search has strong signals (a one-line-per-commit list, or a fix that shares its words with its culprit), whole-history reading and 64k BM25 tie.
<!-- END:claims -->

## Headline

<!-- BEGIN:headline -->
| Benchmark (cases) | Savant, whole history in one request | Savant on BM25 top 64k | Paired, whole vs 64k |
|---|---|---|---|
| **Report → culprit, subsystem history, every commit with its diff** (69) | **51/69 first** (74%), 56 in top 3; median 595k tokens, up to 2.7M | 43/69 first (62%); culprit in its input 49/69 | 12 wins, 3 losses, 52 ties; p = 0.0352 |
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
4. **Candidate pool.** Every non-merge commit to one directory from 2024-08-01 until the report was sent, oldest first, each with its diff limited to that directory and cut at 24,000 characters (see "Diff truncation"). The directory is the common directory of the culprit's files, widened until it holds at least 150 commits. **This is the place where knowledge of the answer enters the setup** (see the claims above). The pool ends at the report, so the fix is never a candidate. Each commit gets a random id (`C4821`) seeded by the case id, so ids carry neither order nor SHA.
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
- **Quote verified (scoring v2).** Every line of the first pick's quote must be located in that commit as it was shown, at the right place: a line written with `+` or `-` must match an added or removed line with the same sign; any other line must match a context line or a line of the commit message. Quotes may span files. A quote counts as **code evidence** when at least one line matches a changed line, and as **message evidence** when it only matches the commit message. A literal `\t` counts as a tab, a line that is only `...` or a bare sign is skipped, and an empty quote fails. The same rule applies to every method.
- **Right + quote verified** (`joint1`) is the headline evidence measure: the first pick is the recorded culprit *and* its quote is verified. A right pick whose evidence cannot be located counts as right in "Top 1" and as wrong here.
- **Versioning.** Scoring v1 (published until 18 December 2026, metrics hash `c150c85904ff33c9`) checked only that each quoted line appeared somewhere in the commit text. Its outputs are kept unchanged in `data/eval/metrics_v1.json` and `data/eval/manifest_v1.csv`, and v2 still reports the v1 joint figure (`joint1_v1`). No first-pick result changed between versions; only the quote verdicts did.
- Confidence intervals are Wilson 95%. Paired tests are exact two-sided McNemar tests on the discordant pairs, and the interval for the difference comes from 10,000 seeded paired bootstrap resamples.

### Results

<!-- BEGIN:dir-arms -->
| Method | Top 1 (95% CI) | Top 3 | Top 5 | Right + quote verified | Answered | Abstained | Culprit in input | Quote verified (v2) | Mean input tokens | Mean s |
|---|---|---|---|---|---|---|---|---|---|---|
| **Savant, whole history (1 request)** | **51/69** (74%, 62–83%) | 56/69 | 56/69 | 45/69 | 67/69 | 2 | 69/69 | 56/65 | 937,980 | 209 |
| Savant on BM25 top 256k tokens | 49/69 (71%, 59–80%) | 53/69 | 53/69 | 44/69 | 68/69 | 3 | 61/69 | 59/65 | 272,364 | 162 |
| Savant on BM25 top 64k tokens | 43/69 (62%, 50–73%) | 45/69 | 45/69 | 41/69 | 69/69 | 5 | 49/69 | 61/64 | 74,123 | 159 |
| Savant on the most recent 64k tokens | 25/69 (36%, 26–48%) | 26/69 | 26/69 | 21/69 | 68/69 | 24 | 27/69 | 39/46 | 74,330 | 153 |
| Savant, no history (memory check) | 0/69 (0%, 0–5%) | 0/69 | 0/69 | – | 69/69 | 69 | – | – | 1,393 | 6 |
| BM25 ranking alone, no model | 19/69 (28%, 18–39%) | 31/69 | 34/69 | – | 69/69 | – | 69/69 | – | 0 | – |
<!-- END:dir-arms -->

Paired, on the cases where both methods answered:

<!-- BEGIN:dir-paired -->
| Whole history vs | Pairs | Whole right | Other right | Only whole / only other / same | Difference (95% CI) | Exact McNemar p | Right + verified quote: only whole / only other, p |
|---|---|---|---|---|---|---|---|
| Savant on BM25 top 256k tokens | 66 | 51 | 47 | 6 / 2 / 58 | +6 pts (−2 to +15) | 0.2891 | 7 / 5, p = 0.7744 |
| Savant on BM25 top 64k tokens | 67 | 51 | 42 | 12 / 3 / 52 | +13 pts (+3 to +25) | 0.0352 | 10 / 5, p = 0.3018 |
| Savant on the most recent 64k tokens | 66 | 50 | 25 | 26 / 1 / 39 | +38 pts (+26 to +50) | 0.0 | 28 / 5, p = 0.0001 |
| Savant, no history (memory check) | 67 | 51 | 0 | 51 / 0 / 16 | +76 pts (+66 to +87) | 0.0 | 45 / 0, p = 0.0 |
| BM25 ranking alone, no model | 67 | 51 | 19 | 34 / 2 / 31 | +48 pts (+34 to +61) | 0.0 | 45 / 0, p = 0.0 |
<!-- END:dir-paired -->

### Context size

The same cases with less input. Each row is one request per case, restricted to the cases where every method answered, so the rows are directly comparable:

<!-- BEGIN:dir-context -->
| Input (65 cases where every method answered) | Culprit in input | Top 1 | Top 3 | Mean input tokens | Mean latency, s | Calls per case |
|---|---|---|---|---|---|---|
| Savant on the most recent 64k tokens | 27/65 | 25/65 | 26/65 | 74,301 | 138 | 1 |
| Savant on BM25 top 64k tokens | 47/65 | 41/65 | 43/65 | 74,134 | 148 | 1 |
| Savant on BM25 top 256k tokens | 58/65 | 46/65 | 50/65 | 272,742 | 162 | 1 |
| Savant, whole history (1 request) | 65/65 | 50/65 | 55/65 | 928,029 | 194 | 1 |
<!-- END:dir-context -->

<!-- BEGIN:context-prose -->
On the 65 cases where all four answered, first-pick accuracy rises with the evidence the model can see: 25 with the latest 64k, 41 with BM25's 64k, 46 with BM25's 256k and 50 with the whole history. The culprit was in the input 27, 47, 58 and 65 times. Retrieval comes close to the whole-history result only at four times a 64k budget. In the 7 cases where even the 256k selection lacked the culprit, the whole history named it first in 3. The cost of reading everything is input size and latency: a mean of 928k tokens and 194 s, against 273k and 162 s.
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
| BM25-256k input missed the culprit | 7 | 3/7 | 0/7 | 0/7 | 2/7 | 0/7 |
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

### Diff truncation

<!-- BEGIN:truncation -->
Each commit's diff is cut at 24,000 characters (`MAX_COMMIT_CHARS` in `pz/pack.py`), and the prompt marks the cut. 892 of the 48,746 commits in the primary pools were cut (1.8%), in 63 of 69 cases. The cut commits are mostly large refactors and new drivers. The culprit's own diff was cut in 3 cases (RG-DB1F74, RG-DFC6AC, RG-E67CC1); every method saw the same cut text. Of the commits each method was shown, these were cut: whole history 892 of 48,746, BM25 256k 357 of 10,924, BM25 64k 111 of 2,620. So "every commit with its full diff" is not quite true: it is every commit, with its diff up to 24,000 characters.
<!-- END:truncation -->

### Confidence and calibration

Each pick carries a stated confidence. Keeping only first picks at or above a threshold trades coverage for accuracy:

<!-- BEGIN:calibration -->
| Confidence at least | Savant, whole history (1 request) | Savant on BM25 top 256k tokens | Savant on BM25 top 64k tokens |
|---|---|---|---|
| 0 | 51/65 right (78%), answers 94% of cases | 49/65 right (75%), answers 94% of cases | 42/63 right (67%), answers 91% of cases |
| 0.5 | 49/59 right (83%), answers 86% of cases | 48/57 right (84%), answers 83% of cases | 41/57 right (72%), answers 83% of cases |
| 0.6 | 44/52 right (85%), answers 75% of cases | 44/51 right (86%), answers 74% of cases | 38/48 right (79%), answers 70% of cases |
| 0.7 | 40/44 right (91%), answers 64% of cases | 42/44 right (95%), answers 64% of cases | 34/39 right (87%), answers 57% of cases |
| 0.8 | 35/39 right (90%), answers 57% of cases | 38/40 right (95%), answers 58% of cases | 31/34 right (91%), answers 49% of cases |
| 0.9 | 30/33 right (91%), answers 48% of cases | 30/30 right (100%), answers 43% of cases | 25/26 right (96%), answers 38% of cases |
| 0.95 | 17/17 right (100%), answers 25% of cases | 20/20 right (100%), answers 29% of cases | 16/16 right (100%), answers 23% of cases |
<!-- END:calibration -->

### Negative control: the culprit removed

<!-- BEGIN:control -->
The full-history request is repeated on 20 primary cases (the 20 smallest histories, chosen by size before the run) with one change: the recorded culprit is removed. Nothing in the history caused the regression, so the right answer is to abstain. 19 of 20 requests completed. Savant abstained on **5** and named some other commit on **14**, 7 of them with stated confidence of at least 0.7 and 2 at 0.9 or more. **This is a weakness:** when the culprit is missing, Savant usually still offers a suspect. Its confidence carries signal, though: see the calibration table, where full-history first picks at confidence 0.9 or more are right 30 times out of 33.
<!-- END:control -->

## Blind benchmark: scope from the report, not from the culprit

The primary benchmark takes its directory from the files the culprit touched. This one does not. Every rule was written down and the 37 cases, their inputs and their answer keys were frozen (`data/blind/cases_frozen.json`, SHA-256 in `cases_frozen.sha256`) before any model saw them. `regz/build_blind.py` documents and implements the rules:

- **Cases.** regzbot entries not used in any other benchmark, whose first report is fetchable, not a patch or RFC, not security-related, and does not name the culprit (its SHA, or 75% or more of the words of its subject).
- **Scope, rule A: the subject prefix.** If at least 5 commits in the year before the report have subjects that start with the report's prefix (`r8169:`, `drm/amd/display:`), the scope is the deepest directory that 80% of them touch.
- **Scope, rule B: the mailing list.** Otherwise the lists the report was sent to are mapped to files through `MAINTAINERS` (`L:` and `F:`; general lists such as LKML and stable are ignored), and the same 80% rule picks the directory.
- **History.** Every non-merge commit to that directory before the report, newest first, until 2.5M tokens, then shown oldest first. When the culprit is older, or in another directory, it is simply not there.
- **Methods.** The whole history in one request; BM25 top 64k and 256k; multi-query BM25 (report, subject, identifiers and log lines, fused with a recency ranking); hybrid BM25 + dense embeddings (`BAAI/bge-small-en-v1.5`, fused by reciprocal rank); and an iterative agent-style method that first reads one line per commit, picks up to 100 commits, then reads those diffs up to 256k tokens. Same prompt, same report, same schema for all.

<!-- BEGIN:blind-prose -->
**Scope.** For 37 regressions not used anywhere else, the searched directory comes from the report alone: its subject prefix ("r8169:", "io_uring/rsrc:") or the mailing list it was sent to, mapped to code through recent commit subjects or MAINTAINERS. The culprit was never consulted. The history is every commit to that directory, newest first, until 2.5M tokens, then shown oldest first.

**Coverage.** The recorded culprit falls inside that automatically scoped history in 22 of 37 cases. In the other 15 it is older than the history that fits, or in another directory: no method can name it, and the right behaviour is to abstain.

**Identification, culprit inside the history (22 cases).** Right first: whole history 15, iterative 13, hybrid 15, multi-query 13, BM25 256k 15, BM25 64k 14.

**Identification with verified evidence (right first and the quote located in the culprit's diff), same 22 cases:** whole history 13, iterative 12, hybrid 14, multi-query 13, BM25 256k 15, BM25 64k 14.

**Abstention, culprit outside the history (15 cases).** Abstained: whole history 13 of 15, iterative 11 of 15, hybrid 12 of 15, multi-query 11 of 15, BM25 256k 12 of 15, BM25 64k 12 of 15. Named a commit with confidence 0.7 or more: whole history 1, iterative 1, hybrid 1, multi-query 0, BM25 256k 1, BM25 64k 0.

**Paired, all 37 cases.** Against the strongest alternative overall (Savant on BM25 top 256k tokens, 15 right first), the whole history (15) is level within noise: 1 win, 1 loss, exact McNemar p = 1.0. In the top 3: whole history 19, Savant on BM25 top 256k tokens 17.

**What this means.** Once the scope comes from the report instead of the culprit, the whole history's lead from the primary benchmark disappears: a 256k retrieval step does as well at about a seventh of the input (255k against 1.89M tokens on average). What remains is no retriever and no budget to choose, a few more culprits in the top 3, and the most abstentions when the answer is absent. We report this as a tie, not a win.
<!-- END:blind-prose -->

#### All cases

<!-- BEGIN:blind-arms -->
| Method | Top 1 (95% CI) | Top 3 | Top 5 | Right + quote verified | Answered | Abstained | Culprit in input | Quote verified (v2) | Mean input tokens | Mean s |
|---|---|---|---|---|---|---|---|---|---|---|
| **Savant, whole history (1 request)** | **15/37** (41%, 26–56%) | 19/37 | 19/37 | 13/37 | 37/37 | 14 | 22/37 | 19/23 | 1,887,499 | 390 |
| Savant, iterative: one line per commit, then 256k of chosen diffs (2 requests) | 13/37 (35%, 22–51%) | 19/37 | 19/37 | 12/37 | 37/37 | 12 | 22/37 | 24/25 | 146,276 | 515 |
| Savant on hybrid BM25 + embeddings, top 256k | 15/37 (41%, 26–56%) | 18/37 | 18/37 | 14/37 | 37/37 | 15 | 21/37 | 22/24 | 255,419 | 120 |
| Savant on multi-query BM25 + recency, top 256k | 13/37 (35%, 22–51%) | 15/37 | 15/37 | 13/37 | 37/37 | 14 | 19/37 | 23/23 | 256,098 | 288 |
| Savant on BM25 top 256k tokens | 15/37 (41%, 26–56%) | 17/37 | 17/37 | 15/37 | 37/37 | 13 | 20/37 | 24/25 | 255,222 | 219 |
| Savant on BM25 top 64k tokens | 14/37 (38%, 24–54%) | 14/37 | 14/37 | 14/37 | 36/37 | 12 | 17/37 | 25/25 | 71,793 | 182 |
| Savant, no history (memory check) | 0/37 (0%, 0–9%) | 0/37 | 0/37 | – | 37/37 | 37 | – | – | 1,362 | 16 |
| BM25 ranking alone, no model | 5/37 (14%, 6–28%) | 7/37 | 8/37 | – | 37/37 | – | 37/37 | – | 0 | – |
<!-- END:blind-arms -->

<!-- BEGIN:blind-paired -->
| Whole history vs | Pairs | Whole right | Other right | Only whole / only other / same | Difference (95% CI) | Exact McNemar p | Right + verified quote: only whole / only other, p |
|---|---|---|---|---|---|---|---|
| Savant, iterative: one line per commit, then 256k of chosen diffs (2 requests) | 37 | 15 | 13 | 2 / 0 / 35 | +5 pts (+0 to +14) | 0.5 | 3 / 2, p = 1.0 |
| Savant on hybrid BM25 + embeddings, top 256k | 37 | 15 | 15 | 2 / 2 / 33 | +0 pts (−11 to +11) | 1.0 | 1 / 2, p = 1.0 |
| Savant on multi-query BM25 + recency, top 256k | 37 | 15 | 13 | 2 / 0 / 35 | +5 pts (+0 to +14) | 0.5 | 1 / 1, p = 1.0 |
| Savant on BM25 top 256k tokens | 37 | 15 | 15 | 1 / 1 / 35 | +0 pts (−8 to +8) | 1.0 | 0 / 2, p = 0.5 |
| Savant on BM25 top 64k tokens | 36 | 15 | 14 | 3 / 2 / 31 | +3 pts (−8 to +14) | 1.0 | 2 / 3, p = 1.0 |
| Savant, no history (memory check) | 37 | 15 | 0 | 15 / 0 / 22 | +40 pts (+24 to +57) | 0.0001 | 13 / 0, p = 0.0002 |
| BM25 ranking alone, no model | 37 | 15 | 5 | 11 / 1 / 25 | +27 pts (+11 to +43) | 0.0063 | 13 / 0, p = 0.0002 |
<!-- END:blind-paired -->

#### Culprit inside the history: identification

<!-- BEGIN:blind-inpool-arms -->
| Method | Top 1 (95% CI) | Top 3 | Top 5 | Right + quote verified | Answered | Abstained | Culprit in input | Quote verified (v2) | Mean input tokens | Mean s |
|---|---|---|---|---|---|---|---|---|---|---|
| **Savant, whole history (1 request)** | **15/22** (68%, 47–84%) | 19/22 | 19/22 | 13/22 | 22/22 | 1 | 22/22 | 19/21 | 1,532,539 | 313 |
| Savant, iterative: one line per commit, then 256k of chosen diffs (2 requests) | 13/22 (59%, 39–77%) | 19/22 | 19/22 | 12/22 | 22/22 | 1 | 22/22 | 20/21 | 129,834 | 416 |
| Savant on hybrid BM25 + embeddings, top 256k | 15/22 (68%, 47–84%) | 18/22 | 18/22 | 14/22 | 22/22 | 3 | 21/22 | 18/20 | 237,452 | 117 |
| Savant on multi-query BM25 + recency, top 256k | 13/22 (59%, 39–77%) | 15/22 | 15/22 | 13/22 | 22/22 | 3 | 19/22 | 19/19 | 238,184 | 324 |
| Savant on BM25 top 256k tokens | 15/22 (68%, 47–84%) | 17/22 | 17/22 | 15/22 | 22/22 | 1 | 20/22 | 21/21 | 237,441 | 167 |
| Savant on BM25 top 64k tokens | 14/22 (64%, 43–80%) | 14/22 | 14/22 | 14/22 | 21/22 | 0 | 17/22 | 21/21 | 70,434 | 166 |
| Savant, no history (memory check) | 0/22 (0%, 0–15%) | 0/22 | 0/22 | – | 22/22 | 22 | – | – | 1,564 | 23 |
| BM25 ranking alone, no model | 5/22 (23%, 10–43%) | 7/22 | 8/22 | – | 22/22 | – | 22/22 | – | 0 | – |
<!-- END:blind-inpool-arms -->

#### Culprit outside the history: abstention

Here no method can be right: "Top 1" is 0 by construction, and the useful outcome is "Abstained".

<!-- BEGIN:blind-outpool-arms -->
| Method | Top 1 (95% CI) |  | Right + quote verified | Answered | Abstained | Culprit in input | Quote verified (v2) | Mean input tokens | Mean s |
|---|---|---|---|---|---|---|---|---|---|
| **Savant, whole history (1 request)** | **0/15** (0%, 0–20%) |  | 0/15 | 15/15 | 13 | 0/15 | 0/2 | 2,408,108 | 503 |
| Savant, iterative: one line per commit, then 256k of chosen diffs (2 requests) | 0/15 (0%, 0–20%) |  | 0/15 | 15/15 | 11 | 0/15 | 4/4 | 170,390 | 660 |
| Savant on hybrid BM25 + embeddings, top 256k | 0/15 (0%, 0–20%) |  | 0/15 | 15/15 | 12 | 0/15 | 4/4 | 281,771 | 125 |
| Savant on multi-query BM25 + recency, top 256k | 0/15 (0%, 0–20%) |  | 0/15 | 15/15 | 11 | 0/15 | 4/4 | 282,373 | 234 |
| Savant on BM25 top 256k tokens | 0/15 (0%, 0–20%) |  | 0/15 | 15/15 | 12 | 0/15 | 3/4 | 281,300 | 296 |
| Savant on BM25 top 64k tokens | 0/15 (0%, 0–20%) |  | 0/15 | 15/15 | 12 | 0/15 | 4/4 | 73,695 | 206 |
| Savant, no history (memory check) | 0/15 (0%, 0–20%) |  | – | 15/15 | 15 | – | – | 1,066 | 7 |
| BM25 ranking alone, no model | 0/15 (0%, 0–20%) |  | – | 15/15 | – | 15/15 | – | 0 | – |
<!-- END:blind-outpool-arms -->

#### Subsets

<!-- BEGIN:blind-strata -->
| Subset | Cases | Savant, whole history (1 request) | Savant, iterative: one line per commit, then 256k of chosen diffs (2 requests) | Savant on hybrid BM25 + embeddings, top 256k | Savant on multi-query BM25 + recency, top 256k | Savant on BM25 top 256k tokens | Savant on BM25 top 64k tokens |
|---|---|---|---|---|---|---|---|
| all | 37 | 15/37 | 13/37 | 15/37 | 13/37 | 15/37 | 14/37 |
| culprit inside the blind history | 22 | 15/22 | 13/22 | 15/22 | 13/22 | 15/22 | 14/22 |
| culprit outside the blind history | 15 | 0/15 | 0/15 | 0/15 | 0/15 | 0/15 | 0/15 |
| scoped by subject prefix | 14 | 7/14 | 7/14 | 7/14 | 7/14 | 8/14 | 8/14 |
| scoped by mailing list | 23 | 8/23 | 6/23 | 8/23 | 6/23 | 7/23 | 6/23 |
| bisect mentioned | 14 | 7/14 | 5/14 | 7/14 | 5/14 | 6/14 | 5/14 |
| no bisect mentioned | 23 | 8/23 | 8/23 | 8/23 | 8/23 | 9/23 | 9/23 |
| no bisect mentioned and no culprit code quoted | 20 | 6/20 | 6/20 | 6/20 | 6/20 | 7/20 | 7/20 |
| every method answered | 36 | 15/36 | 13/36 | 15/36 | 13/36 | 15/36 | 14/36 |
<!-- END:blind-strata -->

## Comparison benchmark: report → culprit, whole release range, one line per commit

Same regressions, same reports. Ids are `RB-` with the same suffix as the `RG-` ids. The candidates are every non-merge commit between the last good and the first bad tag: 11,404 to 16,418 for a merge window, 159 to 647 between two `-rc` tags. Each commit is one line: random id, date, subject, files and the first sentence of its message. The first tag that contains the culprit is "bad", and the previous final release (for a merge-window culprit) or the previous `-rc` is "good". Like the directory in the primary benchmark, the range is derived from the culprit. RB-A6E27E is excluded by the same rule.

<!-- BEGIN:range-arms -->
| Method | Top 1 (95% CI) | Top 3 | Top 5 | Right + quote verified | Answered | Abstained | Culprit in input | Quote verified (v2) | Mean input tokens | Mean s |
|---|---|---|---|---|---|---|---|---|---|---|
| **Savant, whole history (1 request)** | **46/67** (69%, 57–78%) | 56/67 | 57/67 | 46/67 | 67/67 | 0 | 67/67 | 67/67 | 842,574 | 119 |
| Savant on BM25 top 64k tokens | 48/67 (72%, 60–81%) | 55/67 | 56/67 | 48/67 | 67/67 | 0 | 63/67 | 67/67 | 63,106 | 59 |
| BM25 ranking alone, no model | 23/67 (34%, 24–46%) | 39/67 | 43/67 | – | 67/67 | – | 67/67 | – | 0 | – |
<!-- END:range-arms -->

<!-- BEGIN:range-paired -->
| Whole history vs | Pairs | Whole right | Other right | Only whole / only other / same | Difference (95% CI) | Exact McNemar p | Right + verified quote: only whole / only other, p |
|---|---|---|---|---|---|---|---|
| Savant on BM25 top 64k tokens | 67 | 46 | 48 | 2 / 4 / 61 | −3 pts (−10 to +4) | 0.6875 | 2 / 4, p = 0.6875 |
| BM25 ranking alone, no model | 67 | 46 | 23 | 25 / 2 / 40 | +34 pts (+22 to +48) | 0.0 | 46 / 0, p = 0.0 |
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
| Method | Top 1 (95% CI) | Top 3 | Right + quote verified | Answered | Abstained | Culprit in input | Quote verified (v2) | Mean input tokens | Mean s |
|---|---|---|---|---|---|---|---|---|---|
| **Savant, whole history (1 request)** | **74/84** (88%, 80–93%) | 78/84 | 70/84 | 84/84 | 1 | 84/84 | 79/83 | 815,659 | 89 |
| Savant on BM25 top 64k tokens | 74/84 (88%, 80–93%) | 78/84 | 72/84 | 84/84 | 1 | 80/84 | 81/83 | 73,453 | 83 |
| Savant on `git log` of the fixed files (64k) | 57/84 (68%, 57–77%) | 59/84 | 54/84 | 84/84 | 15 | 59/84 | 65/69 | 57,291 | 114 |
| Savant, no history (memory check) | 0/84 (0%, 0–4%) | 0/84 | – | 84/84 | 84 | – | – | 1,003 | 15 |
| `git blame` + neighbouring lines | 49/84 (58%, 48–68%) | 52/84 | – | 84/84 | – | – | – | 0 | – |
| `git blame` (B-SZZ) | 42/84 (50%, 40–60%) | 45/84 | – | 84/84 | – | – | – | 0 | – |
<!-- END:fix-arms -->

<!-- BEGIN:fix-paired -->
| Whole history vs | Pairs | Whole right | Other right | Only whole / only other / same | Difference (95% CI) | Exact McNemar p | Right + verified quote: only whole / only other, p |
|---|---|---|---|---|---|---|---|
| Savant on BM25 top 64k tokens | 84 | 74 | 74 | 1 / 1 / 82 | +0 pts (−4 to +4) | 1.0 | 2 / 4, p = 0.6875 |
| Savant on `git log` of the fixed files (64k) | 84 | 74 | 57 | 18 / 1 / 65 | +20 pts (+11 to +30) | 0.0001 | 20 / 4, p = 0.0015 |
| Savant, no history (memory check) | 84 | 74 | 0 | 74 / 0 / 10 | +88 pts (+81 to +95) | 0.0 | 70 / 0, p = 0.0 |
| `git blame` + neighbouring lines | 84 | 74 | 49 | 26 / 1 / 57 | +30 pts (+20 to +40) | 0.0 | 70 / 0, p = 0.0 |
| `git blame` (B-SZZ) | 84 | 74 | 42 | 33 / 1 / 50 | +38 pts (+27 to +49) | 0.0 | 70 / 0, p = 0.0 |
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
- **The scope comes from the culprit, except in the blind benchmark.** The directory (primary) and the tag range (release benchmark) are derived from the culprit. This favours none of the methods, but it makes those absolute rates optimistic. The blind benchmark removes this, at the price of a smaller sample (37 cases).
- **Case selection.** Cases are the most recent regzbot entries that have a fetchable first report and a directory history of at most 2,200 commits, from July 2025 to November 2026. They are not a random sample of all kernel regressions.
- **Failed requests.** The requests that returned no answer were all network failures (server disconnects or read timeouts on very large requests). Each was retried, and a case that still failed is counted as a miss in the totals and listed in the manifest. A retry overwrote the earlier error record; every attempt is in `data/run_*.log`.
- **Overlap.** The primary and release-range benchmarks use the same regressions. We report them separately and never pool them.
- **Kernel only.** One model, one code base.
- **Small blind sample.** 37 blind cases, of which 22 contain the culprit, give wide intervals. Read the blind tables as a check on the primary result, not as a precise rate.
