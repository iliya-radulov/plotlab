# Housekeeping report: synthetic test data

All committed test data is now invented. The real files stay only in `data/`
(git-ignored); no real file name, sample name or serial number is left in the current files.

**The git history still holds the old files.** Earlier commits, also those already on
GitHub, contain the 50-row excerpts of the real files, their names and the old
screenshots. History was not touched, as asked. Clean it before making the repository
public (it is private now).

## How to run
```
cd ~/Tools/plotlab
./plotlab.sh tests/fixtures/ppms_loop.dat
.venv/bin/python -m pytest -q
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/python tests/make_fixtures.py      # writes tests/fixtures/ again
```

## What was done
1. **Housekeeping.** README paths are `~/Tools/plotlab`; `license = "MIT"` in
   `pyproject.toml`; `NEXT.md` with the seven ideas.
2. **Fixtures.** `tests/make_fixtures.py` writes all 19 files from formulas and seeded
   noise. It reads nothing from `data/`.

   | File | Format |
   |---|---|
   | `ppms_loop.dat` | PPMS VSM, header line first, ISO-8859-1 |
   | `ppms_loop_header.dat` | PPMS VSM with `[Header]`/`[Data]`, placeholder instrument lines, ISO-8859-1 |
   | `ppms_loop_blank_line.dat` | PPMS VSM, blank first line, UTF-8 |
   | `sps_log.csv`, `sps_log_2.CSV` | SPS log: semicolon, decimal comma, names + units rows, Datum/Zeit |
   | `xrd_stepscan.dat` | step scan: five header lines, ten counts per line |
   | `xrd_pattern.xy`, `two_columns_tab.dat` | two columns, no header (spaces / tab) |
   | `monthly_counts.csv`, `daily_scores.csv` | monthly counts with a `#` column; ISO dates with a text column |
   | `hourly_prices.parquet`, `daily_prices.parquet`, `daily_weather.parquet` | time as a column / as the index / many columns |
   | `comments_footer.txt`, `whitespace_decimal_comma.txt`, `broken_*` | small text and broken files |

3. **Screenshots.** All three `docs/*.png` were made again from the synthetic PPMS files.
4. **Names.** Replaced in code, tests, README, CLAUDE.md and the phase reports (below).

## Names: before and after
Pattern: the eleven names and IDs from the request. They are not repeated here, because
this file is committed too; the full, unmasked "before" list was sent separately.

**Before: 90 lines in 19 files, plus 7 fixture file names.**

| File | Lines | Line numbers |
|---|---|---|
| CLAUDE.md | 2 | 20 21 |
| PHASE1_REPORT.md | 8 | 24 25 26 27 28 30 66 69 |
| PHASE2B_REPORT.md | 2 | 23 85 |
| PHASE2_REPORT.md | 2 | 20 110 |
| PHASE3B_REPORT.md | 1 | 158 |
| PHASE4C_REPORT.md | 1 | 30 |
| README.md | 3 | 79 274 278 |
| src/plotlab/loaders/\_\_init\_\_.py | 2 | 7 9 |
| the PPMS fixture with a header block | 2 | 19 20 |
| tests/test_checks_and_derived.py | 8 | 17 18 32 80 86 87 95 112 |
| tests/test_controller.py | 17 | 63 71 77 91 181 182 183 184 185 187 188 207 248 260 331 349 353 |
| tests/test_datasets.py | 4 | 22 181 184 192 |
| tests/test_full_samples.py | 7 | 13 14 15 16 17 19 20 |
| tests/test_gui_polish.py | 2 | 270 271 |
| tests/test_gui_smoke.py | 5 | 46 110 117 174 251 |
| tests/test_import_options.py | 6 | 10 42 43 48 50 93 |
| tests/test_loaders_samples.py | 7 | 20 28 57 68 76 84 115 |
| tests/test_plotting.py | 6 | 127 136 146 170 278 373 |
| tests/test_session.py | 5 | 85 114 284 313 355 |

**After: 0 lines, 0 file names** (`git grep` over all tracked files, binary files included).
The other old names (the `.xy` file, the third-party CSV and Parquet files, the weather
stations) are gone too.

## Verified by automated tests
```
739 passed, 1 skipped in 12.24s
ruff check: All checks passed!   ruff format --check: 60 files already formatted
```
* The skipped test is `test_full_samples.py`, which needs `data/`. Run against the real
  files in `~/Tools/plotlab/data` (read only): 13 passed.
* New `tests/test_fixtures.py`: the committed fixtures are exactly what the script writes.

## Checked by hand only
* Old and new fixtures compared with the loader: same import options, warnings and empty
  columns for all 13 tables. No data row of an old text fixture is in a new one.
* The three screenshots. A wheel built with the new `license` line has `License-Expression: MIT`.

## Decisions I made
* **`test_full_samples.py` lists `data/`** instead of naming files, and counts the expected
  rows from each file itself. The old fixed row counts are gone with the names.
* **Phase reports:** all file names generalised, with a note at the top. Also removed from
  them: the fit result, row numbers and scan ranges of real samples.
* **CLAUDE.md:** the sample table now describes the synthetic files, and one rule was added:
  no real file names or data in the repository. Its line about the project folder still
  says `~/Documents/plotlab`, since only the README paths were asked for.
* **`setuptools>=77`** (was 68) as the build requirement: older versions reject
  `license = "MIT"`. It is not a new dependency.
* **Weather is daily**, as written in the request; the old file was hourly, so its `hour`
  column is gone.
* The idea about the step-scan reader in `NEXT.md` uses the neutral file name.

## Noticed, not changed
* A short, steady ramp (about 50 rows or fewer) drawn as a heatmap is treated as an area and
  interpolated, not shown as a path. The real logs are long enough not to be affected.
