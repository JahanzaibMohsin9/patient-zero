# Patient Zero: results

Three experiments, all on real Linux kernel history, all scored against ground truth that kernel developers wrote down themselves. Every Savant request is one call to `subq-savant-1.4` with `reasoning_effort: high` and a JSON schema. Every raw answer is in [`data/runs`](data/runs), and the per-case scores are in `data/scores*.json`.

| | Experiment 3 | Experiment 2 | Experiment 1 |
|---|---|---|---|
| Input | a user's regression report | a user's regression report | a bug fix |
| History read | one line per commit, every commit between the last good and first bad tag | full diffs, every commit to the culprit's directory since 2024-08-01 | full diffs, every commit to the subsystem since 2024-08-01 |
| Size | 159 to 16,418 commits; 1.08M tokens mean for a merge window | 150 to 2,200 commits; up to 2.5M tokens | 320 to 1,220 commits; 816k tokens mean |
| Truth | culprit recorded by the kernel regression tracker after bisecting | same | the developer's `Fixes:` tag |
| Cases | 67 regressions | <!-- E2-N --> regressions | 84 fixes + 21 decoys |

## Experiment 3: from a report to the culprit, reading the whole release

The question a regression report asks is "which of the commits between the version that worked and the version that broke did this?" Today the answer comes from `git bisect`: for a merge window of about 13,000 commits that is about 14 rounds of build, install, boot and test, usually done by the person who reported the problem.

Patient Zero sends the report and one line for every commit in the range (random id, date, subject, files touched, first sentence of the message) in one request, and asks for up to five ranked candidates.

**Cases.** The kernel regression tracker [regzbot](https://linux-regtracking.leemhuis.info/regzbot/resolved/) lists resolved regressions with the culprit commit and a link to the first report. From the 2,301 resolved entries, [`regz/build_regz.py`](regz/build_regz.py) took the most recent mainline ones whose culprit is in the clone (since 2024-08-01), whose first linked message is a report rather than a patch, at least 200 characters long after cleaning, written after the culprit was committed, and does not contain the culprit's subject line. Quoted text, bisect logs, trailers and every commit hash or quoted subject are removed from the report. [`regz/build_release.py`](regz/build_release.py) sets the range: the first tag containing the culprit is "bad"; the previous final release (for a merge-window culprit) or the previous `-rc` is "good". 68 cases were built and one was excluded before scoring because its "report" was the tracker's own housekeeping thread, leaving 67.

**Results** (first pick right / culprit in top 5, out of n):

| Method | All (67) | Merge window (52) | -rc to -rc (15) | Mean input tokens, merge window |
|---|---|---|---|---|
| Savant, every commit in the range | **46** / 57 | **31** / 42 | 15 / 15 | 1,076,033 |
| Savant, 64k tokens of BM25 search on the report | 48 / 56 (n=66) | 33 / 41 (n=51) | 15 / 15 | 71,645 |
| BM25 search alone, no model | 23 / 43 | 17 / 30 | 6 / 13 | 0 |

- **Savant does the work that search cannot.** Ranking the 11,404 to 16,418 commits of a merge window by word overlap with the report puts the culprit first 17 times in 52. Savant, reading the same list, puts it first 31 times and in its top five 42 times. That is roughly 14 bisect rounds replaced by one 2-minute request (mean 139 s) in 60% of merge-window cases, and a five-commit shortlist in 81%.
- **The whole range and a 64k search window score the same.** Savant with only the 64k tokens BM25 selects (about 900 of the ~13,000 lines) got 33/51 first in merge windows against 31/52 for the whole range. The two answers agree on the first pick in 57 of 66 cases. Search missed the culprit entirely in 4 merge-window cases where the culprit ranked between 1,165 and 5,013 by BM25; reading everything recovered one of them (a suspend hang caused by an stmmac interrupt change, found at rank 4). The value of the whole range here is that nothing has to be indexed, tuned or trusted to keep the culprit in view; it is not higher accuracy.
- **Reports that already went through bisect** (the reporter wrote "since <commit>", which we removed) are no easier: 16/23 against 30/44 for reports without bisect.
- No whole-range request abstained, and no answer from either Savant arm contained an id that was not in its list.

## Experiment 2: from a report to the culprit, reading full diffs

Same reports, but instead of one line per commit, every commit to the culprit's directory since August 2024 with its full diff, up to 2.5 million tokens. This is what a developer who owns that driver or subsystem would read.

<!-- E2-TABLE -->

## Experiment 1: from a fix to the commit that introduced the bug

Kernel developers end most fixes with `Fixes: <sha> ("subject")`. That line decides which stable kernels get the backport, and 20,721 of the 21,352 kernel CVE records take their affected range from it (counted from vulns.git by [`cve_scan.py`](cve_scan.py)). [`build_cases.py`](build_cases.py) drew 84 fixes (12 each from fs/smb/server, fs/smb/client, io_uring, net/mptcp, net/sched, fs/ext4, net/netfilter) merged 2026-07-01 to 2026-12-18 whose `Fixes:` target falls inside the window, and 21 decoys whose target is older than the window (the right answer is to abstain). The fix is blinded: trailers removed, commit hashes and quoted subjects replaced.

| Method | Right first (84) | In top 3 | No answer | Decoys correctly abstained (21) | Mean input tokens |
|---|---|---|---|---|---|
| Savant, whole subsystem history | **74** | 78 | 1 | 14 | 815,659 |
| Savant, 64k tokens of BM25 search on the fix | **74** | 78 | 1 | 14 | 73,453 |
| Savant, `git log` of the fixed files (64k) | 57 | 59 | 15 | 17 | 57,291 |
| `git blame` of the fix's lines plus neighbours | 49 | 52 | 12 | 9 | 0 |
| `git blame` (B-SZZ) | 42 | 45 | 27 | 13 | 0 |
| Savant, fix only, no history (memory check) | 0 | 0 | 84 | 21 | 1,003 |

- Savant gets 17 to 32 more of the 84 right than the tools developers use today. Fixes that only add code (a missing check, a missing unlock) give `git blame` nothing to point at: B-SZZ got 0 of 17, Savant 15 of 17.
- The quoted lines Savant gives as evidence were found verbatim in the named commit's diff for 69 of 84 first picks.
- **Long context ties search again.** With a fix in hand, BM25 is a very strong retriever: across all 289 eligible fixes, the introducing commit is outside BM25's 64k window for only 8 ([`search_hard.py`](search_hard.py)).
- **No memorization.** Given only the fix, Savant never named the introducing commit (0/84; it abstained every time), so the history it is given is doing the work.

## What this shows and what it does not

- Savant reads a million-token, 13,000-commit release list and a user's prose report together and names the bisected culprit first in 60% of cases and in its top five in 81%. Its answers are checkable: every id exists, every quote is verified.
- In all three experiments, a search-then-read pipeline with a 64k budget scored the same as reading everything. Where long context helps is reliability of coverage (no tuned index, no culprit lost below the cutoff), not accuracy on these sets.
- The release range is derived from the culprit's own first tag. Users usually report "7.2 worked, 7.3 broke", which matches the merge-window ranges; the 15 `-rc` ranges (all solved) are narrower than most users would know, so the merge-window numbers are the realistic ones.
- Reports were screened only for the culprit's subject line. Some reports go further: one iwlwifi report quotes the faulty condition from the culprit's diff, and reports written after bisecting often describe what the culprit changed. Those reports (23 of 67) scored about the same as the rest (16/23 against 30/44), but they are easier than a report from someone who has not bisected.
- Cases skew to the regzbot entries that have a fetchable first report and, for experiment 2, a directory history of at most 2,200 commits. They are the most recent such entries, July 2025 to November 2026, not a random sample of all kernel regressions.
- One run per case and arm, temperature fixed at 1 by the API; no variance estimate. Kernel only.
- The early-warning experiment (flag the buggy commit before any report) was dropped: Savant's reasoning did not finish within the output budget on 1,266-candidate prompts.
