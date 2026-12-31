# Phase 1 report: data layer

*File names in this report are neutral stand-ins: the real files are not named, and the
synthetic files in `tests/fixtures/` have the same names and layouts.*

## What works
- `plotlab.loaders.load_file(path, options=None)` -> `LoadedData` (DataFrame + metadata);
  `load(path)` -> DataFrame. Loader chosen by extension (`.parquet`/`.pq`, `.xy`, `.tsv`),
  everything else is sniffed as a text table.
- `ImportOptions` (manual import controls): encoding, delimiter (incl. any whitespace),
  decimal separator, skip first N lines, header row / none, units row / none, comment
  prefix, skip last N lines, column-name override, quote char, parse-as-date columns,
  date+time combining. `detect_options(path)` only fills these in and returns a
  `DetectionReport` that says what it found.
- Metadata: units (from a units row or from `(unit)` / `[unit]` in the name), skipped
  header lines, comment lines, footer lines, empty columns (hidden by
  `columns()` / `view()` unless `show_empty=True`), date columns, derived columns, warnings.
  `axis_label(col)` gives `AV Force (kN)` and does not repeat a unit already in the name.
- `PresetStore`: named import presets matched by file pattern (`*.xy`), saved as JSON.
- Clear `LoadError` messages for empty, binary, missing, non-Parquet and number-free files,
  wrong encoding and out-of-range header rows.

## What detection found in the real samples (all 13 files in data/)
| File | Encoding | Delimiter | Decimal | Skipped lines | Header | Units row | Columns |
|---|---|---|---|---|---|---|---|
| xrd_pattern.xy | UTF-8 | whitespace | . | 0 | none -> col1, col2 | - | 2 |
| two_columns_tab.dat | UTF-8 | tab | . | 0 | none | - | 2 |
| ppms_loop.dat | ISO-8859-1 (µ = 0xB5) | comma | . | 0 | line 1 | in names | 58 (24 empty) |
| ppms_loop_header.dat | ISO-8859-1 | comma | . | 30 (`[Header]`...`[Data]`) | line 31 | in names | 64 (24 empty) |
| ppms_loop_blank_line.dat | UTF-8 | comma | . | 1 (blank line) | line 2 | in names | 64 (24 empty) |
| xrd_stepscan.dat | UTF-8 | whitespace | . | 5 | none | - | 10 |
| daily_scores.csv | UTF-8 | comma | . | 0 | line 1 | - | 3 (Date parsed) |
| sps_log_2.CSV, sps_log.csv | ISO-8859-1 | semicolon | , | 0 | line 1 | line 2 | 23 + Datetime + Elapsed (s) |
| monthly_counts.csv | UTF-8 | comma | . | 0 | line 1 (`#Count` kept) | - | 2 (Month parsed) |
| *.parquet (3 files) | - | - | - | - | - | - | index reset only for daily_prices |

## How to run
```bash
cd ~/Documents/plotlab
python3.12 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest -q
ruff check . && ruff format --check .
```

## Verified by automated tests (47 tests, pass on Python 3.11, 3.12, 3.13, Linux)
- One loader test per sample file on its 50-row fixture (all 13 files), plus full-size
  row counts for every file in `data/` with no warnings.
- Option overrides: no header, column names, skip rows/footer, wrong decimal, wrong
  encoding, header row out of range, comment prefix + footer detection, whitespace with
  decimal comma, duplicate/blank header names, options JSON round trip, presets.
- Broken files: empty, binary, fake Parquet, no numbers, missing file, folder.

## Checked only by hand
- I looked at the detected column lists of all 13 files. Nothing was run on macOS.

## Decisions I made (with reasons)
- Column names keep their bracketed units (`Moment (emu)`); the unit is also put in
  `meta.units`. Stripping would make `Pressure (Torr)` and `Pressure ()` collide.
- ISO date columns (`2001-01`, `2020-01-01T00:00:00.000`) are parsed as dates by default;
  turn off with `parse_dates=()`. `Datum` + `Zeit` are combined by default into
  `Datetime` and `Elapsed (s)`, inserted after `Zeit`; the originals stay.
- `load()` returns a DataFrame as the brief says; `load_file()` adds the metadata.
- `data/` is git-ignored (your samples, 5 MB); the 50-row fixtures are committed and
  can be regenerated with `python tests/make_fixtures.py` (synthetic data since the
  housekeeping step).
- `requires-python = ">=3.11,<3.14"`, since you have 3.11 to 3.13.

## Open questions
1. **xrd_stepscan.dat** looks like a step-scan XRD file: line 5 holds start, step
   and end, followed by the counts in rows of 10. It is read as 10 count columns
   (what a text editor shows). Do you want a reader that turns it into angle vs counts?
2. CLAUDE.md says `ppms_loop.dat` is UTF-8; it is ISO-8859-1 (µ is the
   single byte 0xB5). The loader handles it; the brief may need correcting.
3. `P.Zeit` (process time hh:mm:ss) and PPMS `Time Stamp (sec)` are left as they are.
   Should either be converted (seconds / real dates)?

## Not done (later phases)
GUI, import-settings dialog, plotting, formulas, sessions, export.
