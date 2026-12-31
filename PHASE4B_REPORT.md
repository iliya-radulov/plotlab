# Phase 4b report: several files in one plot

*File names in this report are neutral stand-ins: the real files are not named, and the
synthetic files in `tests/fixtures/` have the same names and layouts.*

![Three PPMS loops in one plot](docs/phase4b_three_datasets.png)

*Offscreen screenshot: the three synthetic PPMS files from `tests/fixtures/` (Moment vs
Magnetic Field), the second one active. Made again with `QT_QPA_PLATFORM=offscreen` in
the housekeeping step, with the current window.*

## What was built

**Data model** (`src/plotlab/gui/controller.py`, no Qt)
* `Dataset`: one file with its import options, detection report, preset, hidden
  columns, "show empty", column mapping (x, ys, color by, z, x/y error), display
  settings (label, colour, line style, marker, visible, Y axis left/right) and its own
  `FormulaController` and `FitController`. It is the former single-file controller,
  moved into a class of its own.
* `PlotController`: the ordered list of datasets, the active one, and the settings
  shared by the plot (plot type, labels, limits, log, grid, title, legend and the new
  legend position). Every attribute and method of the active dataset can be used on
  the controller (`ctl.loaded`, `ctl.formula`, `ctl.update_spec(...)`), so all
  single-file code (tabs, table, import dialog, presets, export) works unchanged on
  the active dataset.
* New: `add_file` (presets and detection as for `open`; the added file becomes
  active), `remove_dataset`, `move_dataset`, `set_active`, `set_display` (checked),
  `visible_datasets`, `clear`. `open` still starts a new plot with one file. At most
  20 files.
* Mixed X types: a file whose X is of another kind than the plot's (numbers vs
  dates) is refused with a clear message, unless it has a column of the right kind:
  then that column becomes its X and a note says so (e.g. the SPS log in a plot with
  numbers on X gets a number column instead of `Datetime`). If the user later
  makes the X of one dataset a date, that dataset is not drawn and a warning says
  why.

**Drawing** (`src/plotlab/plotting.py`)
* `render_layers(fig, layers, spec)` draws several datasets on shared axes;
  `render` (one dataset) now calls it, so one file is drawn exactly as before (same
  colours, labels, legend, messages; all earlier plotting tests unchanged).
* Colours: fixed colour-blind-safe cycle (Okabe-Ito) when there are several
  datasets; one colour per dataset; several Y columns of one dataset differ by line
  style (scatter: marker). Line style and marker per dataset.
* Second Y axis (twinx) for datasets set to "right"; Y log applies to both axes, Y
  limits to the left one. One legend for both axes, one entry per dataset (and per Y
  column: "label: column"), at the chosen position.
* Axis labels: a typed label wins; otherwise the datasets' own, and if they differ
  the first dataset's label with a note in the status bar.
* Formula and fit curves (and the residual panel) belong to the active dataset only.
* Histogram and bar with several datasets: drawn over each other, semi-transparent.
  Heatmap and contour: the active dataset only (warning). "Color by": only with one
  dataset (warning).
* Display thinning (200k points) counts all datasets together.

**GUI**
* "Datasets" box at the top of the Plot tab: list (tick = visible, select = active,
  colour swatch), Add file…, Remove, ▲ ▼, Label, colour (colour dialog), line
  style, marker, Y axis. File > Add file to plot… (Ctrl+Shift+A, several files at
  once). Dropping several files opens the first and adds the rest.
* Switching the active dataset refreshes the Columns box, the table, the Import
  settings button, and the Formula and Fit tabs (each dataset keeps its own formula,
  parameters, formula columns and fit).
* Legend position combo in the Axes box.

**Sessions** (`src/plotlab/session.py`, version 2)
* Saved: the plot settings, the active dataset, and per dataset the data file
  (absolute + relative), import options, hidden columns, mapping, display, formula,
  formula columns (definitions), fit settings and last result.
* Version 1 files (Phase 4a) are validated with the version 1 rules and become one
  dataset. Version 3 or later: the clear "newer PlotLab" error.
* Missing files: the window asks for each one; Cancel leaves that dataset out with a
  warning, the rest opens. A file that cannot be read is left out the same way. If no
  file can be opened, nothing changes.
* All 4a hardening kept: every value checked (JSON path in the error), per-part
  recovery (plot settings; per dataset: formula columns, mapping, display, formula,
  fit), size limits; new: at most 20 datasets, `active` must point to one, colours
  `#rrggbb`, line style / marker / Y axis / legend position from fixed lists.

**Export** (`src/plotlab/export.py`)
* Plot export draws all datasets (same render code as the window).
* Data export with several visible datasets: one CSV per dataset into a chosen folder
  (default; names from the labels, made safe), one long-form CSV (`dataset, x column,
  x, y column, y, x error, y error, formula, fit`), or the active dataset only. Each
  per-dataset file is the 4a export of that dataset (formula columns, its formula and
  fit curves, optional grid file).
* Fit report: one section per dataset that has a fit (`== Dataset: ... ==` in text,
  a `dataset,<label>` row in CSV). With one file, as in 4a.

## How to run
```
cd ~/Documents/plotlab
.venv/bin/plotlab                       # or: .venv/bin/python -m plotlab
.venv/bin/python -m pytest -q
.venv/bin/ruff check . && .venv/bin/ruff format --check .
```

## Verified by automated tests (729 in total, 244 more than after Phase 4a)
* `tests/test_datasets.py` (15, no window): one file as before (colour, labels,
  status line); add/remove/reorder/active; Open starts a new plot; shared axes,
  legend names and position, Okabe-Ito colours, shared title and limits; different
  units → first label + note; several Y columns of one dataset; hidden datasets;
  right axis; mixed X refused (dates into numbers and numbers into dates), X switched
  to a number column for the SPS log, a dataset made "date" later is not drawn;
  per-dataset formula and fit (only the active fit drawn, each dataset keeps its
  result); display values checked; 20-file limit; heatmap shows the active one;
  **10 datasets × 5000 points: render + draw under 1.5 s** (the whole test, with a
  warm-up draw, takes 0.3 s here).
* `tests/test_session.py` (+5): round trip with xrd_pattern.xy (renamed columns, fit), the
  SPS log (decimal comma, right axis, own colour and line style, two Ys) and the PPMS
  file (hidden column, error column, formula column, hidden dataset, marker), active =
  2nd; a missing file among three (left out, active falls back); an unreadable file
  among three; no file openable → controller unchanged; a hand-written version 1 file.
  The 4a tests were adapted to the version 2 layout.
* `tests/test_session_damaged.py` (348): the fuzz test now runs on a two-dataset
  version 2 session (all new fields: display, active, legend position) **and** on the
  same session written as version 1: each of the 317 places gets each of the 7 bad
  values (2219 cases, about 4 s in total, each under 2 s, only SessionError or
  warnings). Plus JSON-path messages for the new fields, more than 20 datasets,
  `active` out of range, an empty dataset list.
* `tests/test_export.py` (+5): PNG with all datasets (legend, pixel size), one CSV per
  dataset (names, columns per dataset, grid files only where there is a formula,
  "not a folder"), long-form CSV (columns, 60 rows for 2 visible datasets, error and
  fit columns), active-only export, fit report sections (text and CSV).
* `tests/test_gui_session.py` (+4, offscreen window): add files, hide one, switch the
  active dataset (Formula tab follows), colour / right axis / label, move, remove,
  save and reopen the session, export one file per dataset and a PNG; mixed X refused
  in the window; a missing file skipped when the user cancels; dropping two files.

## Checked by hand only
* The original screenshot (three full PPMS files from `data/`, since replaced): legend,
  colours, list and style controls look right. `data/` unchanged.
* Not clicked by a person yet: the colour dialog, the data-export dialog's new
  "All visible datasets" choice, the folder dialog.

## Decisions I made
* **"Each added file goes through the same import dialog"**: I read this as the same
  import path (presets, then detection), as Open does today; the Import settings
  dialog is not opened automatically. Import settings… edits the active dataset and
  "Remember for this pattern" works as before. (See question 1.)
* **File > Open** replaces the whole plot with one file (as before); adding is
  separate. Adding to an empty plot is the same as Open.
* **The added file becomes the active dataset**, so its mapping can be set at once.
* **Mixed X**: switching to a column of the right kind instead of refusing, when the
  file has one (with a note). (See question 2.)
* **Heatmap/contour** show only the active dataset; **"Color by"** only with one
  dataset; **histogram/bar** overlap semi-transparently.
* **Right axis**: its label comes from its datasets; no typed label or limits for it
  (kept simple, as asked).
* **The fit curve** keeps its red colour (as in 4a) also in a plot of several files.
* **Sessions are always saved as version 2**, also with one file. A PlotLab from
  Phase 4a cannot open them (it gives its "newer PlotLab" error).
* `legend_loc` was added to the plot settings (the "existing setting" did not exist
  yet; legend on/off did).

## Ideas for later (not built, as asked)
* Normalising datasets (e.g. by mass, or to the maximum) and a vertical offset
  between them (waterfall plot of XRD scans).
* One fit shared by several datasets (common parameters).
* A per-dataset X shift (e.g. to align peaks or a time origin).
* A typed label and limits for the right Y axis; per-dataset legend order across both
  axes (now: left-axis entries first).

## Open questions
1. When you add a file, should the Import settings dialog open for it every time, or
   only when no preset matches (as now: never automatically)?
2. When an added file's default X is of the other kind, is switching to a column of
   the right kind (with a note) fine, or do you want a plain refusal?
3. The fit curve is red in every plot; with several datasets it can be confused with
   the vermillion dataset colour. Should it take the dataset's colour (dashed), or
   stay red?
