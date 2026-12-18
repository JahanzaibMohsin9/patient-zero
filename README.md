# Patient Zero

**Which commit broke it?** A user reports that something stopped working after a Linux kernel upgrade. Patient Zero reads every commit in that release range (up to 16,418 commits, 1.1 to 1.4 million tokens) together with the report in **one SubQ Savant request**, and names the commit that caused it. Today that answer comes from `git bisect`: about 14 rounds of build, install, boot and test.

[Replay real regressions](https://jahanzaibmohsin9.github.io/patient-zero/) · [Full results](RESULTS.md) · [Raw runs](data/runs) · `#BuiltWithSavant`

## Results

Ground truth is what kernel developers recorded themselves: the culprit the [kernel regression tracker](https://linux-regtracking.leemhuis.info/regzbot/resolved/) logged after bisecting, or the developer's own `Fixes:` tag.

| Task | Savant, whole history in one request | Best search baseline | Tools in use today |
|---|---|---|---|
| **Report → culprit**, all 11,404–16,418 commits of a merge window (52 real regressions) | **31/52 first, 42/52 in top 5**; 1.08M tokens, 139 s per request | BM25 alone: 17/52 first | `git bisect`: ~14 build-boot-test rounds |
| Report → culprit, every range incl. `-rc` (67) | 46/67 first, 57/67 in top 5 | Savant on 64k tokens of BM25: 48/66 | |
| **Fix → commit that introduced the bug** (84 fixes, `Fixes:` tag hidden) | **74/84 first**, 78/84 in top 3; 816k tokens | Savant on 64k tokens of BM25: 74/84 | `git blame`: 49/84 (B-SZZ 42/84) |
| Memory check: fix or report only, no history | 0/84 and 0/<!-- E2-FIXONLY-N --> | | |

Search alone puts the culprit first about one time in three. Savant's first pick is right 60% of the time, and its five-commit shortlist holds the culprit 81% of the time, with no index to build. Reading the whole range does not beat a well-tuned search step that feeds Savant 64k tokens: the two tie in every experiment. [RESULTS.md](RESULTS.md) has every table, how the cases were chosen, and what the numbers do not show.

## How it uses Savant

**Report mode** (experiment 3), one request per regression:

1. **Take the report as written.** The first message of the report thread on lore.kernel.org, fetched raw. Quoted replies, bisect logs, trailers, commit hashes and quoted commit subjects are removed. Reports that contain the culprit's subject line are skipped.
2. **List the whole range.** `git log good..bad`: every non-merge commit, one line each: a random id (`C48213`, so ids carry no order), date, subject, files touched, and the first sentence of the message. A merge window is 11,404 to 16,418 lines and 1.1 to 1.4 million Savant tokens.
3. **Ask once.** The report goes before and after the list. Savant returns up to five ranked ids, each commit's subject as a quote, and how that change produces the symptom, or abstains (`response_format: json_schema`, `reasoning_effort: high`).
4. **Check mechanically.** Every id must exist in the list and every quote must match its commit. The tracker's culprit is used only for scoring.

**Fix mode** (experiment 1) sends a blinded fix and every commit to the subsystem since August 2024 with full diffs (320 to 1,220 commits, 816k tokens on average). Savant returns up to three ids with a 1–6 line verbatim quote from each diff, which is checked line by line against the real commit.

No retrieval step, embedding index or chunking stands between the input and the history. The search arms exist only as baselines.

## Try it

```sh
pip install -r requirements.txt
cp .env.example .env            # add SUBQ_API_KEY
# A kernel clone with history since mid-2024. Blobless is enough for report mode.
git clone --filter=blob:none --no-checkout --shallow-since=2024-07-01 https://github.com/torvalds/linux.git D:/kernel/linux

# Report in, culprit out. The file's first line is the subject; the rest is the report.
python patientzero.py report my-regression.txt --good v7.3 --bad v7.4-rc1

# Fix in, introducing commit out (needs the subsystem's blobs: sparse-checkout set <path>; git backfill --sparse)
python patientzero.py fix <fix-sha> --path net/mptcp
```

Add `--repo <path>` if the clone is elsewhere, and `--json` for machine-readable output.

## Reproduce

```sh
# Experiments 3 and 2: regressions from the kernel regression tracker
python regz/parse_regzbot.py resolved.html data/regz_rows.json   # the saved regzbot "resolved" page
python regz/build_regz.py --limit 70        # fetch first reports, blind them, directory pools
python regz/build_release.py                # release ranges (good..bad) for the same cases
python run.py --cases data/release_cases.json --arms whole,bm25
python run.py --cases data/regz_cases.json --arms whole,bm25,recent,fixonly
python score_reports.py data/release_cases.json release
python score_reports.py data/regz_cases.json dir

# Experiment 1: fixes with Fixes: tags
python build_cases.py --since 2026-07-01 --until 2026-12-18 --window-start 2024-08-01 --per-path 12 \
    fs/smb/server fs/smb/client io_uring net/mptcp net/sched fs/ext4 net/netfilter
python build_decoys.py && python blame_all.py
python run.py --arms whole,bm25,filehist,fixonly
python score.py

python export_replay.py                     # docs/replay.json for the page
```

Every request summary and raw answer is in [`data/runs`](data/runs), one JSON file per case and arm, with the SHA-256 of the exact request body.

## Repository

| File | What it does |
|---|---|
| `patientzero.py` | CLI: `report` (regression report in, culprit out) and `fix` (fix in, introducing commit out) |
| `regz/` | Parse the regression tracker, fetch and blind reports, build directory and release-range cases |
| `build_cases.py`, `build_decoys.py` | Draw real fixes and decoys from kernel history with seeded sampling |
| `pz/pack.py` | Blinding, random ids, prompt assembly, BM25 / recent / file-history arms |
| `pz/blame.py`, `blame_all.py` | B-SZZ and context-blame baselines |
| `pz/savant.py` | Savant client: rate limits, retries, request hashes |
| `run.py`, `score.py`, `score_reports.py` | Run the arms and score them by exact match |
| `search_hard.py` | Find fixes whose origin BM25 cannot reach within budget |
| `export_replay.py`, `docs/` | The replay page |
| `cve_scan.py` | Count how kernel CVE records derive their affected ranges |

Kernel commits are © their authors under GPL-2.0, and reports are public mailing-list posts; this repository quotes them for analysis, with email addresses removed on the page. The code is MIT-licensed.
