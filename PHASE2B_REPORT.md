# Phase 2b report: Phase 2 fixes + error bars, heatmap, contour

*File names in this report are neutral stand-ins: the real files are not named, and the
synthetic files in `tests/fixtures/` have the same names and layouts.*

## How to run

```bash
cd ~/Documents/plotlab
source .venv/bin/activate
plotlab                          # or: python -m plotlab [file]
pytest -q                        # 156 tests, includes the offscreen Qt smoke tests
ruff check . && ruff format --check .
```

No new dependencies (heatmap and contour use matplotlib only, no SciPy).

## Part 1: fixes to Phase 2 (commit `220808c`)

1. **The default mapping never gives an empty plot.**
   - Row counters (`Nr.`, `No`, `Index`, `#`, or an unnamed `col1` of 1, 2, 3, ...) are skipped.
   - Time stamps, time-like columns (`Time ...`, `Zeit`, `Elapsed`, `hour`, `date`, ...) and
     columns plotlab derived are skipped too.
   - If there is a date/datetime column, it is X.
   - Y is always numeric, and it must have values where X has values.
   - Results: `sps_log.csv` → `Datetime` vs `AV Pyro top (°C)`. PPMS `.dat` → `Temperature (K)`
     vs `Magnetic Field (Oe)`. `xrd_pattern.xy` → `col1` vs `col2`. `daily_weather.parquet` →
     `datetime_utc` vs `wind_station_a`.
   - A test opens all 13 fixtures and checks that each draws a curve with no warnings.
2. **Remember for this pattern.**
   - The import dialog has a "Remember for this pattern" checkbox with a pattern box, and a
     "Columns to show" tab for hiding columns.
   - When the box is ticked, OK saves the import settings, the hidden columns and the
     current mapping as a preset. Every later mapping change in the main window updates
     that preset.
   - The next file that matches the pattern opens with that mapping and those hidden
     columns.
   - Unticking the box stops the updates. The preset itself stays.
   - "Save as preset…" also stores the hidden columns. Older preset files still load.
3. **No offset notation.** Tick labels show plain numbers from 1e-4 to 1e10. A PPMS
   time stamp shows as `15500000`, not `+1.55e7`. This applies to the colorbars too.

## Part 2: Phase 2b

- **Error bars:** "X error" and "Y error" columns hold half-widths in the axis unit.
  - Drawn for line, scatter and line+markers, also with color by. Bar charts get Y errors.
  - They are kept when large data is downsampled.
  - Negative values are used as their size, with a warning. X errors are not drawn on a
    date axis.
- **Heatmap:** X, the first ticked Y, and a Z column.
  - If the points lie on a regular grid, it is drawn as a grid of cells (`pcolormesh`).
    The status bar says "Regular grid 60 × 45". Empty cells and repeated points are
    reported.
  - Points count as a grid when their distinct X and Y values, after rounding away float
    noise, fill at least half of the rectangle.
  - Otherwise the points are triangulated (`tripcolor`). The status bar says "Scattered
    points (800), triangulated".
  - Points that all lie on a line give a message instead of a crash.
- **Data that is not a map:** if the points trace a curve (Y changes smoothly with X,
  as in a time series), or if most of the triangulated area would be bridging gaps, the
  data is not interpolated. The points are shown colored by Z, with a message saying
  why. Smaller gaps in real scattered maps (holes, edges) are left empty instead of
  being filled in.
- **Contour:** the same two cases (`contourf` on a grid, `tricontourf` on scattered
  points), with filled levels plus thin black lines. The "Contour levels" box sets the
  number of levels.
- **Z is picked automatically** when you switch to heatmap or contour without one: the
  first measured column that is not X or Y.
- **Controls the plot type does not use are greyed out** (Z, levels, color by, errors).
  Their values are kept for when you switch back, and they cause no warnings.

## Verified by automated tests (156, all pass on the Mac)

| File | Tests | New in this round |
|---|---|---|
| test_plotting.py | 41 | X/Y error bars for 3 types, bar errors, errors + color by, negative errors, errors with downsampling, PPMS Moment ± M. Std. Err., grid detection (shuffled, float noise, missing cells), heatmap on a grid and scattered, contour on both, missing Z, points on a line, no offset on time stamps, SPS time series not interpolated (heatmap and contour), curve detection, a hole in a scattered map left empty |
| test_controller.py | 41 | default mapping for all 13 fixtures, SPS log, counters/time skipped, fallback, remembered mapping + hidden columns across a restart, missing remembered columns, forget, plain presets don't store the mapping, old preset files, Z auto-pick, unused settings kept but not applied, remembered Z/errors |
| test_gui_smoke.py | 9 | all 7 plot types with enabled/disabled controls, hide a column + remember in the dialog, mapping change saved, dialog shows the remembered state |
| loader tests | 65 | unchanged |

## Checked only by hand (offscreen screenshots, not clicked through)

- The SPS log default plot (Datetime vs AV Pyro top).
- The Quantum Design PPMS file: Moment vs Field with M. Std. Err. as error bars.
- Temperature vs a raw PPMS time stamp: plain numbers, no offset.
- A synthetic 60 × 45 grid as a heatmap, and 800 scattered points as a contour.

- Checked against `sps_log.csv`, as you suggested:
  - Process time / SV Temperature / AV abs. pressure, and Process time / AV Pyro top /
    AV Force: before this check, the heatmap filled the whole triangle between the heating
    and cooling ramps with invented colors. Now they are shown as colored points (the
    pump-down from 1000 mbar is visible at the start), with a message.
  - AV Pyro top / AV Force / AV Rel. Piston T: the pyrometer and force values are
    quantized (0.1 steps), so they form a coarse grid. The heatmap shows the average piston
    travel for each pair, with some empty cells; the status bar says so.

## Decisions I made (with reasons)

1. **Named integer columns are not counters.** A column called `Temperature (K)` with
   values 1, 2, 3 could be real data, so only counter-like names and unnamed `col1`
   columns are treated as counters. This keeps acceptance test 1 (column 1 vs 2) working.
2. **With no date column, the PPMS default is Temperature vs Field.** These are the first
   two measured columns. I did not add PPMS-specific rules such as "prefer Moment". With
   "Remember for this pattern" you set Moment vs Field once.
3. **The error columns apply to every ticked Y.** One Y-error column serves all curves.
   Tick only the matching Y if they differ.
4. **Heatmap and contour use only the first ticked Y**, and say so if more are ticked.
5. **The grid is found automatically, with no "regular / scattered" switch.** Forcing
   "regular" on scattered data would mean binning, which you didn't ask for. Tell me if
   you want the switch.
6. **A remembered preset is named after its pattern** (`*.dat`), unless the preset in use
   already has that pattern.

## Open questions

1. The SPS log is a time series, so it can't show a real area heatmap. If you ever have a
   measured map (for example a T–H grid of moments, or a position scan), I'd like to check
   heatmap and contour against it.

PPMS default: kept as Temperature vs Field, as you said.

## Not done

Formulas (Phase 3), sessions, export, QSettings and several files in one plot (Phase 4).
Nothing was pushed; the repository has no remote.
