# PlotLab

A small desktop tool for plotting data files. **Status: Phase 2b (basic GUI with error bars, heatmap, contour).**

## Run the app

```bash
cd ~/Documents/plotlab
source .venv/bin/activate
plotlab                      # or: python -m plotlab
plotlab data/sps_log.csv   # open a file at start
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

## Setup

```bash
cd ~/Documents/plotlab
python3.12 -m venv .venv          # 3.11 and 3.13 also work; not 3.14
source .venv/bin/activate
pip install -e ".[dev]"
```

## Run the tests and the linter

```bash
pytest -q
ruff check . && ruff format --check .
```

`tests/test_full_samples.py` also loads the full-size files in `data/` and is
skipped for any file that is not there.

## Using the data layer

```python
from plotlab.loaders import detect_options, load_file

opts, report = detect_options("data/sps_log.csv")
print(opts.describe())  # encoding=iso-8859-1, delimiter=semicolon, decimal=',', ...
print(report.notes)  # what detection decided, in words

d = load_file("data/sps_log.csv", opts)  # or load_file(path) to auto-detect
d.data  # pandas DataFrame (all columns)
d.columns()  # names, completely empty columns hidden
d.columns(show_empty=True)
d.meta.units["AV Force"]  # "kN"
d.axis_label("AV Force")  # "AV Force (kN)"
d.meta.header_lines, d.meta.comment_lines, d.meta.footer_lines, d.meta.warnings

# override anything and re-read
d = load_file(
    "data/xrd_pattern.xy",
    opts := detect_options("data/xrd_pattern.xy")[0].with_changes(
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
src/plotlab/gui/controller.py  all GUI logic (PlotController), no Qt, tested directly
src/plotlab/gui/       Qt widgets: main_window.py, import_dialog.py, table_model.py
tests/                 pytest; tests/fixtures/ = 50-row copies of data/ + broken files
                       test_gui_smoke.py runs the real widgets on Qt's offscreen platform
tests/make_fixtures.py regenerates the fixtures from data/
data/                  real samples (not modified, not committed)
```
