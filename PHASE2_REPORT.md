# Phase 2 report: small fixes + basic GUI

*File names in this report are neutral stand-ins: the real files are not named, and the
synthetic files in `tests/fixtures/` have the same names and layouts.*

## How to run

```bash
cd ~/Documents/plotlab
source .venv/bin/activate
pip install -e ".[dev]"          # once: adds PySide6 and matplotlib
plotlab                          # or: python -m plotlab   (optionally a file path)
pytest -q                        # 108 tests, includes an offscreen Qt smoke test
ruff check . && ruff format --check .
```

Installed versions on the Mac: Python 3.12.16, PySide6 6.12.1, matplotlib 3.11.2.

## Part 1: small fixes (commit `bec1f53`)

- **Wrong decimal separator warning.** Text columns whose values are all numbers
  written with the other separator give a warning naming the columns and the fix.
  `sps_log.csv` with decimal `.` says "19 column(s) look like numbers but were read as
  text ('AV Pyro top', ...). The decimal separator is '.'; try ','." Works the other
  way round too.
- **Single-column warning** for every format: "The file was read as a single column
  (delimiter: tab). Check the delimiter in the import settings."
- **Option validation.** `ImportOptions.problems()` lists impossible settings
  (negative skip counts, header/units row < 1, header row = units row, bad decimal,
  decimal = delimiter). Loading with them raises `LoadError("Invalid import settings: ...")`
  instead of silently doing something odd.
- **Units row with numbers** gives a warning ("Units row 3 contains numbers (...). It may
  be a data row").
- **Derived columns**, inserted right after their source, originals kept, unit `s`,
  listed in `meta.derived_columns`: `P.Zeit` -> `Process time (s)` and PPMS
  `Time Stamp (sec)` -> `Relative time (s)` (0 at the first row that has a time stamp).
- `.DS_Store` added to `.gitignore`. CLAUDE.md now says the SPS `.dat` is ISO-8859-1.

## Part 2: GUI (Phase 2)

- **Window:** left panel (file, columns, axes, messages); right side the matplotlib
  canvas with its toolbar (zoom, pan, save) and a table with the first 100 rows.
- **Open:** button and drag and drop. A file that cannot be read shows a message box;
  the previous file stays open.
- **Import settings dialog** (text files): the "Detected" box (encoding, delimiter,
  decimal, skipped lines, header and units rows, notes), every `ImportOptions` field,
  a live table preview (re-read 150 ms after any change), the raw first 300 lines with
  line numbers, warnings and errors in the dialog (OK is disabled while the settings
  cannot be read), "Reset to detected", and presets (apply, save as name + pattern,
  delete). A matching preset is applied automatically when a file is opened; the
  status bar says so.
- **Column mapping:** X (any column, or row number), several Y (tick boxes; numeric and
  date columns), color by (numeric column, colorbar). Names are shown with units
  (`AV Force (kN)`). "Show empty columns" toggle.
- **Plot types:** line, scatter, line+markers, histogram, bar. One function each in
  `plotting.py`, registered in `PLOT_TYPES`.
- **Axis options:** title, X/Y label (blank = column + unit), log X/Y, limits (blank =
  auto; text that is not a number turns the box red and is ignored), grid, legend.
  Datetime X axes use matplotlib's concise date format; a UTC index is labelled
  `datetime_utc [UTC]`.
- **Large files:** above 200,000 points (line, scatter, line+markers) each curve is
  thinned to the min and max of each chunk; the status bar says "Showing 200,000 of
  1,000,000 points (min/max envelope, display only; the data is not changed)".
- **Testable without a window:** `gui/controller.py` (`PlotController`) and
  `plotting.py` have no Qt imports. The Qt classes only forward widget changes.

## Verified by automated tests (108 tests, all pass on the Mac)

| File | Tests | What |
|---|---|---|
| test_checks_and_derived.py | 18 | decimal / single-column / units-row warnings, option validation, both derived columns |
| test_plotting.py | 19 | each plot type, color by + colorbar label with unit, axis options, log with no positive values, units in labels, Parquet datetime axis, text Y skipped, min/max downsampling keeps spikes and leaves the data unchanged |
| test_controller.py | 16 | acceptance tests 1-3 at the logic level (3-column CSV line <-> scatter, Parquet, `.xy` columns), default mapping, empty-column toggle, preview without side effects, presets applied on open, bad options keep the file open |
| test_gui_smoke.py | 8 | the real widgets on Qt's offscreen platform: open, switch all plot types, axis controls reach the plot, Parquet disables import settings, broken file shows an error, drag and drop, import dialog round trip (widgets == options for 3 files), live preview warnings and errors, presets in the dialog |
| Phase 1 files | 47 | unchanged except for the new derived columns in the expected shapes |

## Checked only by hand

- I rendered the window offscreen and looked at screenshots: PPMS Moment vs Field
  colored by Temperature, the SPS log against `Datetime`, the Parquet price series,
  the import dialog for the Quantum Design `.dat` (30 header lines), and a generated
  1,000,000-row CSV (downsampled, about 4.7 s from open to drawn).
- I started the app once with the normal macOS (Cocoa) platform for 2.5 s with
  `monthly_counts.csv`; it opened and plotted. I did not click through it by hand,
  so drag and drop from Finder and the file dialog have only been tested in code.

## Decisions I made (with reasons)

1. **Default X/Y are the first two *plottable* columns**, not the first two columns:
   in the PPMS files the first column is the text `Comment`, which cannot be plotted.
   With only one numeric column, it is plotted against the row number.
2. **Histogram uses the first ticked Y column only** (the brief says "of one column") and
   says so in the messages if more are ticked. X is ignored.
3. **Color by** draws a colored line (line), colored points (scatter) or a grey line with
   colored points (line+markers). It is ignored, with a message, for histogram and bar.
4. **Opening a new file** keeps the plot type, grid and legend, and resets mapping, labels,
   log scales and limits. Changing import options keeps the mapping when the columns
   still exist, otherwise it falls back to the default mapping.
5. **Error bars, heatmap and contour** are in CLAUDE.md's Phase 2 list but not in your
   message for this phase, so I left them out.
6. **Offscreen Qt instead of pytest-qt**, so no extra dependency. New runtime
   dependencies: PySide6 and matplotlib (both in the brief's stack).
7. Only one file is opened when several are dropped (multiple files is Phase 4).
8. `Process time (s)` is added only if every `P.Zeit` value is `h:mm:ss`; otherwise there
   is a warning and the column is left as text.

## Open questions

1. Should `Relative time (s)` replace the raw PPMS `Time Stamp (sec)` in the column lists
   (you said you usually delete the time stamp)? It is kept for now.
2. Do you want the last import options remembered automatically per pattern, or only
   when you save a named preset (current behaviour)?
3. xrd_stepscan.dat (step-scan XRD) is still read as 10 count columns, as in Phase 1.

## Not done

Error bars, heatmap, contour, formulas (Phase 3), sessions, export of data, QSettings
(last folder, window layout) and several files in one plot (Phase 4). Nothing was pushed;
the repository has no remote.
