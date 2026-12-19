# Patient Zero

**Which commit broke it?** A user reports that something stopped working after a Linux kernel upgrade. Patient Zero gives SubQ Savant the report plus the whole history of the affected code, every commit with its diff, often more than a million tokens, in **one request**. Savant names the commit that caused the regression and quotes the lines it blames, and the quote is checked against the diff.

We tested this on **69 real kernel regressions** whose answers were recorded by someone else: the kernel's regression tracker, [regzbot](https://linux-regtracking.leemhuis.info/regzbot/resolved/), logged the culprit after developers bisected it. Every response, request hash and scoring rule is in this repository, and every published number can be recomputed offline with no API key.

**[Open the case browser](https://jahanzaibmohsin9.github.io/patient-zero/)** · [Full results](RESULTS.md) · [Manifest (CSV)](docs/eval/manifest.csv) · [Raw responses](data/runs) · `#BuiltWithSavant`

## Results

<!-- BEGIN:headline -->
| Benchmark (cases) | Savant, whole history in one request | Savant on BM25 top 64k | Paired, whole vs 64k |
|---|---|---|---|
| **Report → culprit, subsystem history, every commit with its diff** (69) | **51/69 first** (74%), 56 in top 3; median 595k tokens, up to 2.7M | 43/69 first (62%); culprit in its input 49/69 | 12 wins, 3 losses, 52 ties; p = 0.0352 |
| Report → culprit, release range, one line per commit (67) | 46/67 first | 48/67 first | 2 wins, 4 losses; p = 0.6875 |
| Fix → introducing commit, `Fixes:` tag hidden (84) | 74/84 first | 74/84 first | 1 win, 1 loss; p = 1.0 |

Where the 64k selection left the culprit out (20 of 69 regressions), the whole history still named it first in 12 of 19. Given the report alone, with no history, Savant named 0 of 69. `git blame` heuristics get 49/84 on the fix task, and BM25 alone gets 19/69 on the primary benchmark.
<!-- END:headline -->

<!-- BEGIN:headline-prose -->
Search alone (BM25 with the report as the query) puts the culprit first 19 times in 69. Savant reading the whole history does it 51 times, and in 45 of those its quoted evidence is located in the culprit's diff (56 of 65 first-pick quotes verified, scoring v2). The primary benchmark is the one where the evidence is in the code. The two comparison benchmarks, where search has strong signals, show the long context tying a 64k search step rather than beating it. On 37 blind regressions, scoped from the report alone, the whole history ties the strongest retrieval method (15 against 15 right first for Savant on BM25 top 256k tokens; 19 against 17 in the top 3). When the culprit was outside the history (15 cases), it abstained 13 times, against 12 at best for retrieval. [RESULTS.md](RESULTS.md) has every table and the leakage audit.
<!-- END:headline-prose -->

### Where the long context pays off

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

## Blind benchmark: scope from the report alone

37 further regressions, frozen with every rule before any run. The directory to search comes from the report's subject prefix or mailing list, never from the culprit, so sometimes the culprit is not in the history at all. Rules, all tables and subsets are in [RESULTS.md](RESULTS.md#blind-benchmark-scope-from-the-report-not-from-the-culprit).

<!-- BEGIN:blind-prose -->
**Scope.** For 37 regressions not used anywhere else, the searched directory comes from the report alone: its subject prefix ("r8169:", "io_uring/rsrc:") or the mailing list it was sent to, mapped to code through recent commit subjects or MAINTAINERS. The culprit was never consulted. The history is every commit to that directory, newest first, until 2.5M tokens, then shown oldest first.

**Coverage.** The recorded culprit falls inside that automatically scoped history in 22 of 37 cases. In the other 15 it is older than the history that fits, or in another directory: no method can name it, and the right behaviour is to abstain.

**Identification, culprit inside the history (22 cases).** Right first: whole history 15, iterative 13, hybrid 15, multi-query 13, BM25 256k 15, BM25 64k 14.

**Identification with verified evidence (right first and the quote located in the culprit's diff), same 22 cases:** whole history 13, iterative 12, hybrid 14, multi-query 13, BM25 256k 15, BM25 64k 14.

**Abstention, culprit outside the history (15 cases).** Abstained: whole history 13 of 15, iterative 11 of 15, hybrid 12 of 15, multi-query 11 of 15, BM25 256k 12 of 15, BM25 64k 12 of 15. Named a commit with confidence 0.7 or more: whole history 1, iterative 1, hybrid 1, multi-query 0, BM25 256k 1, BM25 64k 0.

**Paired, all 37 cases.** Against the strongest alternative overall (Savant on BM25 top 256k tokens, 15 right first), the whole history (15) is level within noise: 1 win, 1 loss, exact McNemar p = 1.0. In the top 3: whole history 19, Savant on BM25 top 256k tokens 17.

**What this means.** Once the scope comes from the report instead of the culprit, the whole history's lead from the primary benchmark disappears: a 256k retrieval step does as well at about a seventh of the input (255k against 1.89M tokens on average). What remains is no retriever and no budget to choose, a few more culprits in the top 3, and the most abstentions when the answer is absent. We report this as a tie, not a win.
<!-- END:blind-prose -->

## Evidence, calibration and the negative control

<!-- BEGIN:control -->
The full-history request is repeated on 20 primary cases (the 20 smallest histories, chosen by size before the run) with one change: the recorded culprit is removed. Nothing in the history caused the regression, so the right answer is to abstain. 19 of 20 requests completed. Savant abstained on **5** and named some other commit on **14**, 7 of them with stated confidence of at least 0.7 and 2 at 0.9 or more. **This is a weakness:** when the culprit is missing, Savant usually still offers a suspect. Its confidence carries signal, though: see the calibration table, where full-history first picks at confidence 0.9 or more are right 30 times out of 33.
<!-- END:control -->

## What makes this a benchmark you can check

- **External answer keys.** The kernel community recorded these culprits for its own purposes, months before this project. We labelled nothing.
- **Real inputs.** Each report is the first message of a real lore.kernel.org thread, blinded: quoted text, bisect logs, commit ids and the culprit's subject are removed. Each history is the real git history up to the moment the report was sent.
- **Same prompt, different evidence.** Every method gets the same instructions and the same report. Only the history differs, so a difference in results comes from the evidence.
- **Everything is published.** The manifest has one row per case and method: input tokens, latency, the SHA-256 of the request, the answer, the score and any error. Failures are listed and count as misses. The leakage audit and every exclusion rule are in [RESULTS.md](RESULTS.md).
- **Checkable answers.** Each pick carries a quote from the commit's diff, which `evaluate.py` matches against the commit as it was shown.

```sh
python evaluate.py --check     # recompute every metric from data/runs: standard library only, no key, no network
python sync_docs.py --check    # every table in this README and RESULTS.md matches data/eval/metrics.json
```

**Caveats.** First, in the primary benchmark the directory that bounds each candidate pool is derived from the files the culprit touched. Every method shares that boundary, so the comparisons are fair, but the absolute rates are those of a user who already knows which subsystem broke. The [blind benchmark](#blind-benchmark-scope-from-the-report-alone) removes that help. Second, when the culprit is missing from the history Savant usually still names a suspect: see the negative control. Third, a prediction is a historical lead, not a confirmed cause. We did not rebuild kernels or rerun any regression test, and we do not claim that bisection steps were saved. More limits are listed in [RESULTS.md](RESULTS.md#limitations).

## How it uses Savant

One request per regression (`pz/pack.py`, `pz/savant.py`):

1. **Report:** the user's message, as written, blinded.
2. **History:** every non-merge commit to the affected directory since August 2024, up to the report date, oldest first, each with its diff (cut at 24,000 characters, which affects 1.8% of commits). That is 150 to 2,200 commits. Each commit has a random id (`C4821`), so neither position nor SHA leaks anything.
3. **One call** to `subq-savant-1.4` with `reasoning_effort: high` and a JSON schema. The report comes before and after the history. Savant returns up to five ranked commit ids, each with a verbatim quote from that diff and the mechanism that links the change to the symptom, or it abstains.
4. **Mechanical checks:** every id must exist in the input, and every quoted line must be located in its commit: `+` and `-` lines among the added and removed lines, other lines in the context or the commit message (scoring v2). The tracker's culprit is used only for scoring.

There is no retrieval step, embedding index or chunking between the report and the history. The retrieval methods exist only as baselines, and they use the same prompt.

## Try it

```sh
pip install -r requirements.txt
cp .env.example .env            # add SUBQ_API_KEY
# A kernel clone with history since mid-2024
git clone --filter=blob:none --no-checkout --shallow-since=2024-07-01 https://github.com/torvalds/linux.git D:/kernel/linux

# A report in, ranked suspects out. The first line of the file is the subject, the rest is the report.
python patientzero.py report my-regression.txt --good v7.3 --bad v7.4-rc1

# A fix in, the commit it fixes out (needs the subsystem's blobs: sparse-checkout set <path>; git backfill --sparse)
python patientzero.py fix <fix-sha> --path net/mptcp
```

Add `--repo <path>` if the clone is elsewhere, and `--json` for machine-readable output.

## Reproduce from scratch

```sh
# Primary and release-range benchmarks: regressions from the kernel regression tracker
python regz/parse_regzbot.py resolved.html data/regz_rows.json     # the saved regzbot "resolved" page
python regz/build_regz.py --limit 70                              # fetch and blind reports, build directory pools
python regz/build_release.py                                      # release ranges for the same cases
python run.py --cases data/regz_cases.json --arms whole,bm25,recent,fixonly
python run.py --cases data/regz_cases.json --arms bm25 --budget 256000
python run.py --cases data/release_cases.json --arms whole,bm25

# Fix benchmark: fixes with Fixes: tags
python build_cases.py --since 2026-07-01 --until 2026-12-18 --window-start 2024-08-01 --per-path 12 \
    fs/smb/server fs/smb/client io_uring net/mptcp net/sched fs/ext4 net/netfilter
python build_decoys.py && python blame_all.py
python run.py --arms whole,bm25,filehist,fixonly

# Blind benchmark: scope from the report (rules in regz/build_blind.py), then every method
python regz/build_blind.py select --n 60    # the eligible list runs out at 37 cases
python regz/build_blind.py pools && python regz/build_blind.py merge
python run_blind.py            # whole, report only, BM25 64k/256k, multi-query, scan -> iterative, embeddings -> hybrid
python blind_offline.py        # retrieval coverage without any model call

# Negative control: the 20 smallest primary histories, culprit removed
python run.py --cases data/regz_cases.json --arms nocul --only $(python -c "import json;print(','.join(json.load(open('data/control_cases.json'))['cases']))")

# Audits
python audit_truncation.py && python audit_fixes.py && python check_public.py

# Score, then publish
python prepare_evidence.py     # freeze commit text, BM25 rankings and the leakage audit into data/evidence/
python evaluate.py             # data/eval/ and docs/eval/: metrics, manifest
python sync_docs.py            # write the tables in README.md and RESULTS.md
python export_browser.py       # docs/data/: the case browser
```

## Repository

| Path | What it does |
|---|---|
| `evaluate.py` | Offline evaluator: every metric, the paired tests, the manifest. Standard library only |
| `sync_docs.py` | Writes the tables in README.md and RESULTS.md from `metrics.json`, or checks them |
| `prepare_evidence.py` | Freezes the commit text, BM25 rankings and leakage audit the evaluator needs |
| `data/runs/` | Every Savant response: content, token usage, latency, request SHA-256, what was shown |
| `data/eval/`, `docs/eval/` | `metrics.json`, `manifest.json`, `manifest.csv` |
| `regz/` | Parse regzbot, fetch and blind reports, build the directory and release-range cases |
| `build_cases.py`, `build_decoys.py`, `pz/blame.py` | Fix benchmark: cases, decoys, `git blame` baselines |
| `pz/pack.py`, `pz/savant.py` | Prompt assembly, random ids, the BM25 and recent arms; Savant client with retries and request hashes |
| `run.py` | Runs the methods over a case file |
| `patientzero.py` | CLI: `report` and `fix` |
| `export_browser.py`, `docs/` | The case browser on GitHub Pages |
| `regz/build_blind.py`, `run_blind.py`, `run_small.py`, `embed_rank.py`, `blind_offline.py` | Blind benchmark: frozen case selection and report-derived scope, the run orchestration, dense ranking, offline coverage |
| `audit_truncation.py`, `audit_fixes.py`, `check_public.py` | Diff-truncation audit, maintainers' `Fixes:` confirmation, pre-reveal leak check of the published site |
| `score.py`, `score_reports.py` | Earlier per-benchmark scorers, kept for history. `evaluate.py` is the source of every published number |

Kernel commits are © their authors under GPL-2.0, and reports are public mailing-list posts. This repository quotes them for analysis, with email addresses removed on the page. The code is MIT-licensed.
