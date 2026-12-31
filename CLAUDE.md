# Brief for Claude Code: "PlotLab", a desktop tool for plotting data files

## Who and why
I am a materials scientist. I currently plot data by writing matplotlib code in Jupyter notebooks every time. I want a small desktop GUI instead: pick a file, pick which columns are X and Y, pick the plot type, optionally enter a formula (LaTeX), and see the plot. It runs on Ubuntu and macOS. It is for my own use, so correctness and clarity matter more than polish.

## Hard rules (read first)
1. **Do not guess the format of my text/ASCII data files.** They are plain-text (`.txt`, possibly `.dat`) files whose layout varies. My real sample files are in `data/` (the project folder is `~/Documents/plotlab`). If there is none, STOP and ask me for one. Write that loader only after reading the real samples and tell me what you inferred (header lines, delimiter, comment markers, units row, number of columns).
2. Work in small phases (below). After each phase: run the tests, commit, and print a short report (what works, how to run it, what is not done). Do not start the next phase until the report is written.
3. Never use `eval()` or `exec()` on formula text. Formulas go through SymPy (`parse_latex` / `sympify` with a restricted namespace) and `lambdify` with numpy.
4. Keep the data layer, the formula layer and the GUI separate, so each can be tested without a window.
5. Do not add dependencies beyond the list below without asking.
6. When something is ambiguous, ask me. Do not invent features.

## The sample files (already inspected; design the loaders around these)
The names below are the synthetic files in `tests/fixtures/` (invented content, 50 rows each, written by `tests/make_fixtures.py`). They have the layout of my real files, which stay only in `data/` (git-ignored). Never put real file names, sample names or data into the repository. Do not assume anything beyond what is listed; re-inspect the files yourself before coding.

| File | What it is | Layout quirks the loader must handle |
|---|---|---|
| `xrd_pattern.xy` | XRD-like pattern | Two whitespace-separated numeric columns, **no header**, a trailing empty line. Name columns `col1, col2` (or X/Y). |
| `ppms_loop.dat` | PPMS VSM magnetometer export, ~60 columns | **Comma-separated** despite the `.dat` extension, CRLF, ISO-8859-1 (`µ` is the single byte 0xB5, not UTF-8), the first line is the header, many columns are completely empty, the first data row has a text comment in the first column, column names contain spaces, units in brackets, apostrophes and quotes (`Coil Signal' (mV)`). Typical use: Moment (emu) vs Magnetic Field (Oe), or vs Temperature (K). |
| `sps_log.csv` | SPS (spark plasma sintering) process log, 23 columns | **Semicolon** separated, **decimal comma**, **ISO-8859-1 encoding** (not UTF-8), CRLF, **two header rows** (column names, then units such as `M-0C`, `kN`, `mbar(a`), separate `Datum` (dd.mm.yyyy) and `Zeit` (hh:mm:ss) columns, numbers like `1,00E3` and `5,00E-2`, column names with trailing spaces. Offer a combined datetime column and an elapsed-seconds column. |
| `monthly_counts.csv` | monthly time series | Standard comma CSV, `Month` as `YYYY-MM` text (offer "parse as date"), column name `#Count` begins with `#`, so it must not be treated as a comment line. |
| `daily_prices.parquet` | daily price series | One value column `price_eur_mwh`; the time column `datetime_utc` is the pandas **index** (timezone-aware UTC). Call `reset_index()` so it shows up as an ordinary selectable column, and format datetime axes properly. |

Loader design consequences:
- Detection order: extension first (`.parquet`, `.xy`), then sniffing for text files: try encodings UTF-8, then ISO-8859-1; sniff delimiter among `,` `;` tab and whitespace; detect decimal comma; detect whether the first row is a header (non-numeric) and whether the second row is a units row.
- **Manual import controls are a Phase 1 requirement, not a later extra** (headers in my files are always different and were the biggest pain in my previous pipeline, like Origin's import wizard). The loader function takes an explicit `ImportOptions` object, and auto-detection only fills in its default values. Options: encoding; delimiter (incl. "any whitespace"); decimal separator; **skip the first N lines**; **header row number** (or "no header", then `col1, col2, ...`); **units row number** (or none); **comment prefix** (or none); skip last N lines; "use these column names" override. Changing any option re-reads the file and refreshes the preview immediately. Last-used options can be remembered per file name pattern (for example `*.xy`) as a "import preset" that I can save and name.
- Always provide a small **"Import settings" dialog** showing what was detected (encoding, delimiter, decimal, header rows, skipped rows) with a live preview, where I can override it. Auto-detection is a convenience, never a black box.
- Empty columns should be hidden by default, with a toggle to show them.
- Units go into a separate metadata dict and are shown in axis labels automatically (`Moment (emu)`).
- Keep one synthetic file per format in `tests/fixtures/` (add new ones to `tests/make_fixtures.py`) and write one loader test per file.

## Stack
- **Python 3.12** in a fresh venv inside the project (`python3.12 -m venv .venv`). I also have 3.14 and probably 3.11 installed; do not use 3.14 (PySide6 and other wheels may be missing). If 3.12 is missing on my Mac, tell me and suggest `brew install python@3.12` or `uv`.
- GUI: **PySide6** with matplotlib's `FigureCanvasQTAgg` and `NavigationToolbar2QT` (zoom, pan, save).
- Data: pandas (+ pyarrow for Parquet), numpy.
- Formulas: SymPy, with `antlr4-python3-runtime` for `parse_latex` (note the version pin SymPy requires).
- Tests: pytest. Lint: ruff.
- Layout: `src/plotlab/` with `loaders/`, `formula.py`, `plotting.py`, `gui/`, plus `tests/`, `data/` (my samples, do not modify), `README.md`.

## Features

### Phase 1: data layer, no GUI
- A loader registry: `load(path) -> pandas.DataFrame`, chosen by file extension and, where needed, by sniffing the content.
- Loaders: CSV/TSV, Parquet, and plain-text/ASCII tables (`.txt`, `.dat`): auto-detect delimiter (whitespace, tab, comma, semicolon), skip comment/header lines, optional decimal comma, optional column names from the header row (otherwise `col1, col2, ...`). Check this against my real samples first.
- Each loader also returns metadata: units if present, header text, comment lines.
- Tests with small fixture files, including a broken file (clear error message, no crash).

### Phase 2: basic GUI
- Window layout: left panel with controls, right side the plot canvas with the matplotlib toolbar.
- File: "Open" button and drag-and-drop; the loaded columns appear in a table preview (first 100 rows).
- **Column mapping** (the main design question): dropdowns for X, a multi-select list for Y (several curves), optional "color by" and "error bars" columns. Column names are shown with their units if known. Default: first column is X, second is Y.
- Plot type switch: line, scatter, line+markers, histogram (of one column), bar, heatmap (X, Y, Z columns on a regular or scattered grid), 2D contour. More types should be easy to add: one function per type in `plotting.py`, registered in a dict.
- Axis options: labels, log/linear for each axis, limits, grid, title, legend on/off.
- Large files: if more than about 200k points, downsample for display only (keep the min/max envelope) and tell me in the status bar.

### Phase 3: formulas
- A formula box where I type LaTeX, for example `y = A \sin(\omega x) + c` or `\frac{\sqrt{y_1}}{x}`.
- Column names are the variables (map names with spaces or special characters to safe symbols and show me the mapping). Extra symbols (A, omega, ...) automatically become parameters with value boxes or sliders.
- The result can be plotted as a new curve, either as a derived column or as an overlay on the data, and added to the exported data.
- Show a rendered LaTeX preview of the parsed formula, and a clear error message when parsing fails. Never crash the GUI on bad input.
- Option: fit parameters to the data with `scipy.optimize.curve_fit`, shown as a result table. Only after the basics work.

### Phase 4: quality of life
- Save and load a "session" (JSON: file path, column mapping, plot type, formulas, axis settings).
- Export: PNG, PDF, SVG at chosen size and DPI; export the plotted data (including derived columns) as CSV.
- Remember the last folder and the window layout (QSettings).
- Multiple files overlaid in one plot (each with its own mapping).

## Acceptance tests (I will check these myself)
1. Open a CSV with 3 columns, plot column 1 vs 2 and 1 vs 3, switch between line and scatter.
2. Open a Parquet file, same thing.
3. Open a real `.txt` ASCII sample and see the same columns I see in my text editor.
4. Type `y = A \sin(\omega x)` with sliders for A and omega, and see the curve move.
5. Type a broken formula: the app shows an error and keeps running.
6. Save a PDF figure and a session, close, reopen the session, get the same plot.

## What I want from every report
- The exact commands to run the app and the tests.
- A list of what was verified by an automated test and what was only checked by hand.
- Open questions and decisions you made on your own (with the reason).
- The output of `git log --oneline` and the test summary, so that I can paste them to my reviewer.
