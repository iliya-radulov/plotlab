# Phase 4a report: sessions, export, settings

*File names in this report are neutral stand-ins: the real files are not named, and the
synthetic files in `tests/fixtures/` have the same names and layouts.*

## What was built

**Sessions** (`src/plotlab/session.py`, no Qt)
* `save_session(ctl, path)` writes `*.plotlab.json` (`"app": "PlotLab"`, `"version": 1`),
  atomically (temporary file, then rename). Contents: data file (absolute path, path
  relative to the session, format), import options, hidden columns, show-empty toggle,
  plot settings (mapping, type, labels, limits, log, grid, title, legend), formula (text,
  mode, edited aliases, parameters with value/min/max, curve settings), formula columns
  as definitions (name, unit, formula, mode, parameter values, aliases), fit settings
  (fixed parameters, bounds, X or row range, show fit/residuals) and the last fit
  result (values, standard errors, R², RMSE, points, warnings). No data values.
* `read_session(path)` checks the file: missing file, broken JSON (with line/column),
  not a PlotLab session, version not a number, newer version ("saved by a newer
  PlotLab ... please update"), missing parts. All are `SessionError` with a plain
  message.
* `find_data_file` tries the absolute path, then the relative one (a folder moved
  together with its session still works).
* `apply_session(ctl, state, data_path)` opens the data file with the saved import
  options (falls back to detection, with a warning, if they no longer fit), makes the
  formula columns again, restores the plot settings, aliases, parameters, formula and
  fit settings, and runs the fit again if one was saved. Everything that no longer fits
  is left out and listed as a warning: missing columns, formula columns that cannot be
  made, aliases of missing columns, fit rows beyond a shorter file, a fit that now gives
  another R².
* `fingerprint(ctl)` is the session state as text; the window compares it with the
  state at the last open/save for the `*`.

**Export** (`src/plotlab/export.py`, no Qt)
* `export_figure`: PNG, PDF, SVG at width x height in cm or inch, DPI, transparent
  background. Default 16 x 10 cm, 300 dpi (1890 x 1181 px). The plot is drawn again on
  a figure of the export size with the same render code and the window's zoom (when
  the window has the same axes). The size is rounded to whole pixels, so the PNG has
  exactly `round(inches * dpi)` pixels.
* `plotted_data` / `export_csv`: X (or `Row`), Y columns, color/Z, error columns,
  formula columns, the formula curve evaluated on every row, the fit curve (empty
  outside the fit range) and the residuals if they are shown. Every row, not the
  thinned display. Headers with units (`Moment (emu)`). Delimiter `,` `;` tab space,
  decimal `.` or `,` (must differ), optional `#` lines with the source file, the
  formula, formula columns and the fit. Zoned times are written in UTC without zone,
  as on the axis.
* `export_fit_report`: `.txt` (aligned) or `.csv`: parameter, value, standard error,
  fitted or fixed; R², RMSE, points, range (X or rows); formula, fitted column, X
  column, data file, bounds, fit notes.

**GUI**
* Menu File: Open data file (Ctrl+O), Open session (Ctrl+Shift+O), Save session (Ctrl+S),
  Save session as, Export plot (Ctrl+E), Export plotted data, Export fit report, Reset
  settings, Quit.
* Title `PlotLab: name.plotlab.json*` (or the data file name before the first save).
  Closing or opening another session with unsaved changes asks Save / Discard / Cancel.
* Missing data file: a message with both paths that were tried, then a file dialog.
  Cancel leaves the window as it was. Changed file: the session opens and a message
  lists what was left out.
* Export dialogs: figure (format, width, height, unit (switching keeps the physical
  size), DPI, transparent, shows the pixel size) and CSV (delimiter, decimal, comment
  lines; refuses equal delimiter and decimal).
* `plotlab file.plotlab.json` opens a session at start.

**Settings** (`src/plotlab/gui/settings.py`): QSettings "PlotLab"/"PlotLab": last data,
session and export folders, the two export dialogs, window geometry, both splitters.
Reset settings clears them (import presets stay). `PLOTLAB_SETTINGS_FILE` puts them in an
INI file instead; `tests/conftest.py` sets it for every test run.

## How to run
```
cd ~/Documents/plotlab
.venv/bin/plotlab                       # or: .venv/bin/python -m plotlab
.venv/bin/plotlab my.plotlab.json       # open a session
.venv/bin/python -m pytest -q
.venv/bin/ruff check . && .venv/bin/ruff format --check .
```

## Verified by automated tests (48 new, 348 in total)
* `tests/test_session.py` (21): round trips on xrd_pattern.xy (renamed columns, line+markers,
  log axis, limits, Gaussian formula, formula column with unit, fixed parameter,
  bounds, X range, residuals), the PPMS file (hidden columns, error column, alias,
  formula column, row range), the SPS log (decimal comma options) and the prices
  Parquet (date formula column `dayofyear`, `weekday` formula, date fit range, fit
  values equal). Each checks the whole saved state and the data table are identical.
  The file has no data values. Moved folder (relative path), missing file, changed file
  (lost column: formula column, alias, plot columns), fit rows beyond a shorter file,
  import options that no longer fit, newer version, broken JSON and 7 other bad files,
  `.plotlab.json` suffix, infinite bounds as null.
* `tests/test_export.py` (17): PNG pixel sizes (16 x 10 cm @300 = 1890 x 1181,
  4 x 3 in @100 = 400 x 300, 8.5 x 6 cm @600), transparent PNG, PDF and SVG non-empty
  with the right header, zoom kept, bad options, CSV columns/rows/fit range/formula
  column values, `;` + decimal comma, date column and row number, fit report text/CSV.
* `tests/test_gui_session.py` (10): save/open in the window (formula, parameter box,
  title), `*` and ask-on-close (cancel, save), missing data file (choose / cancel),
  changed file message, bad and newer session errors, export from the window (PNG size,
  remembered export folder), dialog values remembered, splitter layout remembered and
  reset, menu entries, and that the tests use the temporary settings file.

## Checked by hand only
* Save + reopen + PDF + CSV export of all five full files in `data/`, through the
  window offscreen (each under 0.15 s, no warnings). The sessions went to a scratch
  folder; `data/` is unchanged.
* No `~/Library/Preferences` PlotLab file appeared during the test runs.
* Not yet looked at on screen: the dialogs' layout and the Save/Discard question box.

## Decisions I made
* **Session = data file + settings, recomputed on load.** As asked, formula columns and
  fits are stored as definitions; the saved fit result is only used to warn when the
  new fit differs (R² compared at 1e-6).
* **Opening a different data file starts a new unsaved session** (title shows the data
  file name). Otherwise Ctrl+S would overwrite the old session with another file.
* **Changing import options in the window counts as an unsaved change**, because they
  are part of the session.
* **Export redraws instead of copying the screen**, so the size and DPI are exact. The
  zoom is taken from the window only if the number of axes matches (e.g. residual
  panel on in both).
* **CSV formula curve is evaluated on the data rows**, not on the dense grid, so every
  column has the same rows. The dense-grid curve is only for display.
* **Times in CSV**: zoned times are written in UTC with `+00:00` (changed after your
  answer).
* **Ask on close** is a three-button question (Save / Discard / Cancel).
* PIL (already installed with matplotlib) is used in tests only to read the PNG size;
  no new dependency.

## Open questions (answered 2026-12-16)
1. Several-file settings in the session: yes, in Phase 4b (the format can grow).
2. Dense-grid formula curve as a second export file: yes, as an option. Done: a
   checkbox in the data export writes `<name>_formula_grid.csv`.
3. Times in the CSV: written with the zone, `+00:00`. Done.

## Addendum: damaged session files (commit "Session: validate damaged files")
* `read_session` checks every value against a schema (`session.validate`): text only
  where text belongs (names up to 200 characters, formula up to 2000, labels up to
  1000, paths up to 4096), finite numbers with |x| <= 1e300 (JSON `NaN`, `Infinity`,
  `1e400`, `10**400` are refused), whole numbers within bounds (grid points 2..100000,
  contour levels 1..1000, rows up to 1e9), true/false for switches, list sizes capped
  (10000 columns, 200 parameters, 200 formula columns), fit range dates must parse.
  Files over 20 MB and absurdly nested JSON are refused. Any problem is a
  `SessionError` that names the JSON path, e.g. "bad.plotlab.json is damaged at
  /formula/parameters/0/value: number too large or not finite. Nothing was changed."
  Unknown keys are ignored.
* `apply_session` restores the parts one by one (formula columns, plot settings,
  formula, fit). A part that fails is left at its defaults, with a warning; the
  others are still restored. Saved import settings that fail (also invalid ones such
  as an unknown encoding) fall back to detection with a warning.
* The window catches anything left: the normal error dialog with a one-line message
  (the traceback goes to the log), and the window shows the controller's state.
* Tests (`tests/test_session_damaged.py`, 133 + 1 GUI test): every one of the 115
  places in a saved session (objects, lists and values) is replaced by each of None,
  -1, 10**400, [1, 2], {"a": 1}, a 100000-character text and a code string; only
  SessionError or warnings come out, each case under 2 seconds (805 cases in about 2
  seconds in total). Plus the examples from the request with their JSON paths, NaN
  literals, deep nesting, an oversized file, a part that fails while applied, and an
  unknown encoding.
