# PlotLab

A small desktop tool for plotting data files (Ubuntu and macOS). **Status: Phase 4c
(polish).**

## Quick start

**Install** (once; Python 3.12, see [Setup](#setup) for details):

```bash
cd ~/Tools/plotlab
python3.12 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

**Start**:

```bash
./plotlab.sh                                 # from the project folder
./plotlab.sh tests/fixtures/xrd_pattern.xy   # open a data file at start
./plotlab.sh work.plotlab.json               # open a saved session at start
```

`plotlab.sh` uses the `.venv` next to it, so it works from any folder
(`~/Tools/plotlab/plotlab.sh`). To start it with a double-click: on macOS,
right-click `plotlab.sh` in Finder > Open With > Other… > Terminal (tick "Always
Open With"); on Ubuntu, right-click > Run as a Program (in Files, Preferences >
Behaviour, set "Executable text files" to "Ask"). With the venv activated,
`plotlab` and `python -m plotlab` do the same.

**Open a file**: **Open…** (Cmd/Ctrl+O) or drag it onto the window. Check what was
detected with **Import settings…**, then pick X and the Y columns. More files in the
same plot: **Add file to plot…** (Cmd/Ctrl+Shift+A) or drop several at once.

**Save a session**: **Save session** (Cmd/Ctrl+S) stores the file paths and every
setting (not the data) in a `*.plotlab.json`; open it with **Open session…**, with
Open…, by dropping it on the window, or as the argument of `plotlab.sh`. The window
title shows the session name; `*` means unsaved changes.

**Where things are stored**:
* Settings (last folders, export options, window layout): macOS
  `~/Library/Preferences/com.plotlab.PlotLab.plist`, Linux
  `~/.config/PlotLab/PlotLab.conf` (File > Reset settings… forgets them).
* Import presets: macOS `~/Library/Preferences/PlotLab/PlotLab/import_presets.json`,
  Linux `~/.config/PlotLab/PlotLab/import_presets.json`.

**Tests**:

```bash
.venv/bin/python -m pytest -q
.venv/bin/ruff check . && .venv/bin/ruff format --check .
```

Help > How to use PlotLab (F1) shows a short guide in the app.

## Features

* Loads CSV/TSV, semicolon files with decimal comma, plain-text tables (`.txt`,
  `.dat`, `.xy`) and Parquet; detection of encoding, delimiter, decimal, header and
  units rows, always visible and changeable in the Import settings dialog; import
  presets per file pattern.
* Line, scatter, line+markers, histogram, bar, heatmap and contour plots; several Y
  columns, colour-by, error bars; labels with units; log scales, limits, grid,
  legend; downsampling of very large files for display only.
* Formulas in LaTeX (SymPy, no `eval`): parameters with sliders, formula columns,
  formula curves.
* Curve fitting (`scipy.optimize.curve_fit`) over an X range or rows, with residuals.
* Several files in one plot, each with its own import settings, columns, formula
  and fit; second Y axis; colour-blind-safe colours.
* Sessions (`*.plotlab.json`); export of the plot (PNG, PDF, SVG), the plotted data
  (CSV) and the fit report.

## Run the app (details)

```bash
cd ~/Tools/plotlab
source .venv/bin/activate
plotlab                              # or: python -m plotlab
plotlab tests/fixtures/sps_log.csv   # open a file at start
```

Open a file with **Open…** or by dropping it on the window. Pick the plot type,
X, one or more Y columns (tick them) and optionally a "color by" column and
X / Y error columns; the plot redraws at once. Plot types: line, scatter,
line+markers, histogram, bar, heatmap and contour. Heatmap and contour use X,
the first ticked Y and a Z column; points on a regular grid are drawn as a grid,
scattered points are triangulated (the status bar says which). Controls that the
current plot type does not use are greyed out.

The default X/Y skips row counters (`Nr.`), time stamps and derived time
columns; a date/datetime column, if there is one, is X. Axis options: title, labels (blank = column name with
unit), log scales, limits (blank = auto), grid, legend. The matplotlib toolbar
above the plot zooms, pans and saves the figure. The first 100 rows are shown
under the plot.

**Import settings…** (text files only) shows what was detected and every
import option, with a live table preview and the raw lines of the file.
Presets save the options under a name and a file pattern (`*.xy`); a matching
preset is applied automatically the next time such a file is opened. A preset
can also hide columns ("Columns to show" tab). Tick **Remember for this
pattern** to keep the import settings, hidden columns and the last column
mapping (X, Y, color by, Z, errors) for files matching the pattern. Presets
are stored in `~/Library/Preferences/PlotLab/PlotLab/import_presets.json` on macOS and
`~/.config/PlotLab/PlotLab/import_presets.json` on Linux.

With more than 200,000 points (line / scatter / line+markers), the plot shows a
min/max envelope of the data and the status bar says so; the data itself is not
changed.

## Formulas (tab "Formula")

Type a formula in LaTeX (default) or in plain text. The parsed formula is drawn
next to the box (matplotlib mathtext, no TeX needed); errors are shown in red and
never close the window. The text is never run as Python: LaTeX goes through
SymPy's `parse_latex`, plain text through a strict whitelist (names, numbers,
`+ - * / ^ ** ( ) ,`, one `=`, known functions) before SymPy's `parse_expr` with
empty builtins.

* **Variables.** Every numeric or date column gets a short name, shown in the
  table "Name in formula / Column": the plotted X and Y are `x` and `y`, others
  are an initial and a subscript (`Temperature (K)` -> `T_em`). Double-click a
  name to change it (letters, digits, `_`; unique; not a function, `pi` or `e`).
  Under the preview, "Columns:" lists which names of the formula are columns.
  `row` is built in: the row number 1, 2, 3, ... as in the table (for example
  `y - a\,row` removes a linear drift); it cannot be renamed. While the plot's X
  is "(row number)", `x` is the row number too.
  In LaTeX a name in the table can be typed as shown (`T_em`, `Tc`); plain LaTeX
  would read those as products of letters. `T_{em}` also works.
* **Parameters.** Every other name (`A`, `\omega`, `T_c`, ...) is a parameter with a
  value box, a slider and an editable min/max (default value 1, range -10..10).
  Moving the slider redraws at once.
* **Constants and functions.** `\pi`, `e`; `\sin \cos \tan \arcsin \arccos \arctan
  \sinh \cosh \tanh \exp \ln \log` (natural log), `\log_{10}`, `\sqrt`, `\sqrt[3]`,
  `|x|`, `\frac`, `^`, `\cdot`, `\times`. Plain text: `sin cos tan asin acos atan
  sinh cosh tanh exp ln log log10 sqrt abs`.
* **Date/time helpers** for date columns: `hour(t)` (0-23), `weekday(t)`
  (0 = Monday), `dayofyear(t)` (1-366), `date(t)` (midnight). In LaTeX write
  `\operatorname{hour}(t)` (or `\mathrm{hour}(t)`, `\text{hour}(t)`). Zoned
  times are taken in UTC. A date column can only be used inside a helper.
* **Output.** "Add as plot curve" overlays the formula (dashed) on line, scatter,
  line+markers and bar plots, evaluated on every data row or on a dense grid of X
  (then only `x` and parameters may be used). "Add as column" adds a column with
  a name and optional unit; it is listed in `meta.derived_columns`, can be used
  for X/Y/color/error, and is made again when the import settings change.
* **Limits.** At most 2000 characters; number literals with at most 15 digits
  and an exponent within ±300; constant exponents up to 1000 in absolute value,
  constants up to about 10^1000, and at most two powers nested inside an
  exponent. Otherwise: "Number or exponent too large" (checked before SymPy
  computes anything, so `9**9**9**9` cannot hang the app).
* **Bad values.** Division by zero gives NaN and the count is shown; so do
  undefined values (log of a negative number). Complex results are refused.

## Fitting (tab "Fit")

Fits the formula of the Formula tab with `scipy.optimize.curve_fit` to the
column named on the left of `=` (if that is a column), otherwise to the first
plotted Y.

* **Parameters.** Tick which ones are fitted; the others stay fixed. Start
  values are the parameter values of the Formula tab (editing either changes
  both). Min / max are optional bounds (blank = none).
* **Range.** "Range by X values": X min / X max (blank = open end; dates for a
  date X), or **Use current zoom** to take the visible X range of the plot.
  "Range by Rows": first and last row, counted from 1 as in the table; with
  X = (row number) in the Plot tab, **Use current zoom** picks the visible rows.
  Use rows to fit one branch of a hysteresis loop (an X range holds both sweep
  directions). The tab shows which X values the rows cover. **All data** clears
  the range. Rows with missing values are left out.
* **Result.** Value and standard error of each fitted parameter, R², RMSE and
  the number of points. The fitted curve is drawn (solid, over the fit range)
  and, if ticked, the residuals in a panel under the plot. **Use fitted values in
  the Formula tab** copies the values into the parameters.
* **Failures** are shown as a message: no convergence, start value outside its
  bounds, too few points, the formula undefined at some points, standard errors
  that cannot be estimated (parameters that depend on each other).

LaTeX forms that do **not** work (each gives a clear message):

| Input | Why / what to write instead |
|---|---|
| `1.5e3` | read as 1.5 * 3 * e; write `1.5 \times 10^{3}` (or use plain-text mode) |
| `\sum`, `\int`, `\lim`, `\frac{d}{dx}`, `x!` | not supported (sums, integrals, derivatives, factorials) |
| `\pm`, `\mathrm{d}`, other commands | not supported; only the commands listed above |
| `\operatorname{foo}(x)` | only the date/time helpers can be written this way |
| `\infty`, `\sqrt{-1}` | only finite real values (`i` is an ordinary name) |
| `y = x = 2`, `x + y = 2`, `x < 2` | one `=` with a single name on the left, no comparisons |
| `T_{a b}`, `T_{a+b}` | subscripts may only contain letters and digits |
| `A(x+1)` | works, but means A times (x+1) (no user functions) |

## Several files in one plot ("Datasets", tab "Plot")

* **File > Add file to plot…** (several files can be selected), the **Add file…**
  button, or drop several files on the window. Each file is read with its own
  import settings (presets and detection as for Open) and has its own X/Y mapping,
  hidden columns, formula and fit. **File > Open data file…** still starts a new
  plot with one file.
* The **Datasets** list: tick = visible; select = the *active* dataset, which the
  Plot, Formula and Fit tabs and the table show; ▲ ▼ change the order (and the
  legend); **Remove**; **Label**, colour, line style, marker and **Y axis**
  (left/right, two axes at most) of the active dataset.
* All datasets share the X axis (and the left Y axis). Axis labels come from the
  datasets unless you type one; if their columns or units differ, the first
  dataset's label is used and a note says so. Numbers and dates cannot share an X
  axis: such a file is refused (or, if it has a column of the right kind, that one
  is used as X, with a note). Plot type, limits, log, grid, title, legend and its
  position are shared by the whole plot. Colours follow a colour-blind-safe cycle
  (Okabe-Ito).
* The formula and fit curves are drawn for the active dataset only. Heatmap and
  contour show the active dataset only; "Color by" is used only with one dataset.
* At most 20 files in one plot.

## Sessions, export and settings (menu "File")

* **Sessions** (`*.plotlab.json`): **Open session…**, **Save session**, **Save
  session as…**; `plotlab work.plotlab.json` opens one at start. A session stores
  the data file (absolute path and path relative to the session), the import
  settings, hidden columns, the plot settings, the formula with its names and
  parameters, the formula columns as formulas, and the fit settings with the last
  result. It never contains the data: formula columns and the fit are computed
  again on opening (with a warning if the fit now gives another R²).
  * Sessions are saved as version 2 (a list of datasets, the active one and the
    plot settings); version 1 files from Phase 4a still open, as one dataset.
  * Data file not found (at either path): you are asked to choose it, file by
    file; cancel leaves that dataset out (the rest still opens).
  * File changed: what still fits is restored; the rest is listed in a message.
  * Broken file or one from a newer PlotLab: a clear error, nothing changes.
  * The window title shows the session (or data file) name, with `*` for
    unsaved changes; closing asks to save them.
* **Export plot (PNG, PDF, SVG)…**: width and height in cm or inch (default 16 x
  10 cm), DPI (default 300), transparent background. The plot is drawn again at
  that size with the same content and zoom as in the window.
* **Export plotted data (CSV)…**: X, the Y columns, error / color / Z columns,
  formula columns, the formula curve and the fit curve (and residuals if shown),
  every row, column names with units. Choose the delimiter and decimal separator
  (default `,` and `.`) and optional `#` comment lines with the source file and
  the formulas. Times with a time zone are written in UTC with `+00:00`. Optionally
  also a second file `<name>_formula_grid.csv` with the formula on its dense X grid
  (the "Grid points" of the Formula tab). With several visible datasets: one file
  per dataset into a folder (default), one long-form file (`dataset, x column, x,
  y column, y, x error, y error, formula, fit`), or the active dataset only.
* **Export fit report…**: `.txt` (aligned text) or `.csv`: parameters with values
  and standard errors (fixed ones marked), R², RMSE, points, range, formula,
  bounds; with several datasets one section per dataset that has a fit.
* **Settings** remembered between runs (QSettings, "PlotLab"): last data, session
  and export folders, the export dialog values, window size and position, panel
  sizes. **Reset settings…** forgets them (import presets are kept). Set the
  environment variable `PLOTLAB_SETTINGS_FILE` to keep them in a file of your
  choice (the tests do this).

## Setup

```bash
cd ~/Tools/plotlab
python3.12 -m venv .venv          # 3.11 and 3.13 also work; not 3.14
source .venv/bin/activate
pip install -e ".[dev]"
```

## Run the tests and the linter

```bash
pytest -q
ruff check . && ruff format --check .
```

`tests/test_full_samples.py` also loads every full-size file it finds in `data/` and is
skipped if there is none.

## Using the data layer

```python
from plotlab.loaders import detect_options, load_file

opts, report = detect_options("tests/fixtures/sps_log.csv")
print(opts.describe())  # encoding=iso-8859-1, delimiter=semicolon, decimal=',', ...
print(report.notes)  # what detection decided, in words

d = load_file("tests/fixtures/sps_log.csv", opts)  # or load_file(path) to auto-detect
d.data  # pandas DataFrame (all columns)
d.columns()  # names, completely empty columns hidden
d.columns(show_empty=True)
d.meta.units["AV Force"]  # "kN"
d.axis_label("AV Force")  # "AV Force (kN)"
d.meta.header_lines, d.meta.comment_lines, d.meta.footer_lines, d.meta.warnings

# override anything and re-read
d = load_file(
    "tests/fixtures/xrd_pattern.xy",
    opts := detect_options("tests/fixtures/xrd_pattern.xy")[0].with_changes(
        column_names=("2theta (deg)", "Intensity (counts)")
    ),
)
```

`load(path, options=None)` returns just the DataFrame.

### Loaders

| Extension | Loader |
|---|---|
| `.parquet`, `.pq` | Parquet. A non-default index (e.g. `datetime_utc`) becomes an ordinary column. |
| `.xy` | Text, delimiter fixed to "any whitespace". |
| `.tsv` | Text, delimiter fixed to tab. |
| anything else (`.csv`, `.dat`, `.txt`, ...) | Text, layout sniffed from the content. |

New loaders: `plotlab.loaders.register_loader(".ext", func)`.

### Import options (`ImportOptions`)

`encoding`, `delimiter` (`,` `;` `\t` or `"whitespace"`), `decimal`, `skip_rows`,
`header_row` (or `None` -> `col1, col2, ...`), `units_row`, `comment_prefix`,
`skip_footer`, `column_names` (override), `quotechar`, `parse_dates`,
`combine_date_time`. Row numbers are 1-based and counted after `skip_rows`.
Auto-detection only fills these in; the rules are documented at the top of
`src/plotlab/loaders/sniff.py`.

`ImportOptions.problems()` lists settings that cannot work (negative skip counts,
header row 0, header row = units row, ...); loading with such options raises `LoadError`.

### Warnings and derived columns

`d.meta.warnings` explains suspicious results without failing:
numeric-looking text columns (wrong decimal separator, with a suggestion), a result
with a single column (check the delimiter), and a units row that contains numbers.

Derived columns are inserted right after their source, which is kept:
`Datum` + `Zeit` -> `Datetime`, `Elapsed (s)` (SPS logs); `P.Zeit` (hh:mm:ss) ->
`Process time (s)`; PPMS `Time Stamp (sec)` -> `Relative time (s)` (0 at the first row).
They are listed in `d.meta.derived_columns`.

Named presets per file pattern (`*.xy`) are stored with
`plotlab.loaders.PresetStore(path).save(name, pattern, options)` and found with
`.match(filename)`.

## Layout

```
src/plotlab/loaders/   data layer (Phase 1)
src/plotlab/plotting.py  PlotSpec + one function per plot type (PLOT_TYPES), no Qt
src/plotlab/formula.py   formula parsing, checks, aliases and evaluation, no Qt
src/plotlab/fit.py       curve_fit wrapper (FitResult), no Qt
src/plotlab/session.py   session files (*.plotlab.json), no Qt
src/plotlab/export.py    figure / CSV / fit report export, no Qt
src/plotlab/gui/controller.py  all GUI logic (PlotController), no Qt, tested directly
src/plotlab/gui/formula_controller.py  formula tab logic (FormulaController), no Qt
src/plotlab/gui/fit_controller.py      fit tab logic (FitController), no Qt
src/plotlab/gui/       Qt widgets: main_window.py, import_dialog.py, formula_panel.py,
                       fit_panel.py, datasets_panel.py, export_dialogs.py,
                       settings.py (QSettings),
                       table_model.py
tests/                 pytest; tests/fixtures/ = synthetic 50-row files + broken files
                       test_gui_smoke.py runs the real widgets on Qt's offscreen platform
tests/make_fixtures.py writes the fixtures (invented values, always the same)
data/                  your own real files (optional, not modified, not committed)
```
