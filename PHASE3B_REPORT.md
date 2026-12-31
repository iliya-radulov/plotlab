# Phase 3b report: fitting

*File names in this report are neutral stand-ins: the real files are not named, and the
synthetic files in `tests/fixtures/` have the same names and layouts.*

Commit `38085e0`. Phase 3a is in `PHASE3A_REPORT.md`.

## New dependency

**scipy** is now in `pyproject.toml`, for `scipy.optimize.curve_fit`. I tested
with scipy 1.18.1. Install it with:

```bash
cd ~/Documents/plotlab
source .venv/bin/activate
pip install -e ".[dev]"
```

## How to run

```bash
plotlab                      # or: python -m plotlab
pytest -q
ruff check . && ruff format --check .
```

## What works

There is a new **Fit** tab, after Plot and Formula. It fits the formula from the
Formula tab.

* **What is fitted.** If the left side of `=` is a column name, that column is
  fitted; otherwise the first plotted Y. The tab names the column.
  - If the formula uses the fitted column itself, you get a message.
* **Parameter table.** It has columns Parameter, Fit (checkbox), Start, Min, Max.
  - Unticked parameters stay fixed at their value.
  - Start is the value from the Formula tab. Editing it in either tab changes
    both.
  - Min and max are optional bounds; blank means no bound. Bounds switch
    curve_fit from Levenberg-Marquardt to trust-region.
* **Fit range.** Type X min and X max (blank means an open end), or press
  **Use current zoom** to take the X range you zoomed to. **All data** clears
  the range.
  - For a date X, type dates (`2020-01-01 12:00`); zoom works too.
  - Rows with missing values are left out.
* **Result.** A table shows each fitted parameter's value and standard error.
  Below it: R², RMSE and the number of points.
  - The fitted curve is drawn solid in red. If the formula uses only `x` and
    parameters, it is a smooth curve over the fit range; otherwise it is drawn
    at the data points.
  - **Show residuals** adds a panel under the plot with the same X.
  - **Use fitted values in the Formula tab** copies the fitted values into the
    parameters.
  - If you change the formula, the file or X after a fit, the old fitted curve
    disappears and the tab asks you to fit again.
* **Failed fits** show a red message, never a crash or a dialog:
  - the fit did not converge (after 20,000 evaluations);
  - a start value is outside its bounds, or min ≥ max;
  - fewer usable points than fitted parameters;
  - the formula is undefined at some points (NaN, division by zero, overflow,
    complex);
  - no parameter is ticked.
  If a fit succeeds but the standard errors cannot be estimated, for example
  `A + B C`, where B and C cannot be told apart, the result shows a warning and
  "n/a" for the errors.

Two Phase 3a improvements came with this commit:

* In LaTeX, column names without a subscript, such as `Tc` or `other`, are now
  read as one name. Before, plain LaTeX read them as T·c.
* Parameters are listed in the order you type them. Before, `c` in `\frac`
  could put it first.

## Verified by automated tests (266 passed, ruff clean)

* `test_fit.py` (16 tests):
  - a sine fit recovers A, ω and c, with small standard errors, R² > 0.999 and
    RMSE ≈ the noise;
  - fixed parameters plus an X range; bounds are respected; NaN rows are
    skipped;
  - six failure cases, each with the right message;
  - too few points, no convergence, and dependent parameters (the warning).
* `test_fit.py`, FitController part:
  - the fitted curve has a dense grid, the residual panel shares X and moves
    the X label;
  - "use fitted values" works, and a changed formula hides the old fit;
  - fixed parameters, bounds, a range with a decimal comma, and range from the
    zoom;
  - input checks, and a formula that uses the fitted column;
  - the target column from the left side of `=`;
  - a fit on the Parquet date X with a range from matplotlib date numbers.
* `test_gui_smoke.py`, new fit test with real widgets offscreen:
  - fits a Gaussian peak; start value edits are shared with the Formula tab;
  - the min bound, the range, residuals shown, the result table and R² row;
  - copy values, "Use current zoom";
  - a failed fit and bad bound input give messages and no dialog.

## Checked by hand only

* An offscreen screenshot of a Gaussian fit to the strongest peak in `xrd_pattern.xy`
  (R² close to 1), with residuals. It is attached to the
  thread.
* A fit of `M_{sat} \tanh((x - H_c)/H_0) + \chi x` to the PPMS loop. It ran,
  but the fit is poor (low R²), because a range in field alone takes both
  branches of the hysteresis loop. See open question 1.
* I did not launch the real (Cocoa) window this time.

## Decisions I made (please check)

1. **The fit range is in X only.** That is what you asked for. For a hysteresis
   loop, the same field range holds both sweep branches. A range by row number
   or by time would separate them. Do you want that as an option?
2. **Start values are shared with the Formula tab** instead of being separate.
   It keeps one set of numbers, and the sliders show where the fit starts.
3. **The fit does not change the parameters by itself.** You press "Use fitted
   values" for that, so the formula curve and the fitted curve can be compared
   first.
4. **The fitted curve covers the fit range only**, not the whole X axis.
5. **No weights.** Each point counts the same. Using an error column as weights
   (`sigma`) would be easy to add if you want it.
6. **The fit result is not saved yet.** It goes with sessions in Phase 4, along
   with formula columns.

## git log --oneline

```
38085e0 Phase 3b: fit formula parameters with scipy curve_fit (Fit tab)
787f80c Add Phase 3a report
6ccc30a Phase 3a: formulas (LaTeX and whitelisted plain text) with a Formula tab
9af9bbd Grid behind the data; full times on short date axes
30231c8 Heatmap/contour: do not interpolate data that traces a path
5a45955 Phase 2b: error bars, heatmap and contour
220808c Phase 2 fixes: default mapping, remembered mapping per pattern, no axis offset
4c1cb8c Phase 2: basic GUI (PySide6 window, import dialog, plotting, controller)
bec1f53 Loader checks: decimal/single-column/units warnings, option validation, derived time columns
0520fd3 Add Phase 1 report
...
```

## Test summary

```
266 passed in 3.9s
ruff check: All checks passed!   ruff format --check: 42 files already formatted
```

## Addendum: fit range by row (asked for on 2026-12-16)

The Fit tab now has **Range by: X values / Rows**.

* Rows are counted from 1, as in the table under the plot. Type the first and
  last row; a blank box means an open end.
* With X = (row number) in the Plot tab, **Use current zoom** picks the visible
  rows. With another X, the button explains this instead of guessing.
* Under the boxes the tab shows what the rows cover, for example "Rows 9 to
  29 of 50; X from 40000 to -40000".
* Each mode keeps its own range, so switching back and forth loses nothing.
* Bad input gives a message, and no fit runs. Bad input means first > last,
  more rows than the file has, 0, 1.5 or text.

**Checked on a real PPMS file.** I fitted the rows of one sweep (from the highest to
the lowest field) with `M_{sat} \tanh((x - H_c)/H_0) + \chi x`.
* Result: R² close to 1, with a plausible coercive field and saturation moment.
* With an X range, the same formula gave a much lower R².

Tests:
* A synthetic loop fits H_c = +1000 on the up branch and -1000 on the down
  branch; the X range does much worse.
* Row checks, zoom to rows, and the rows kept after changing X back.
* A Fit tab smoke test in rows mode, including a bad row number.
* Total: 269 passed, ruff clean.

## Addendum 2: the row number in formulas (agreed on 2026-12-16)

* `row` is a built-in name for the row number (1, 2, 3, ...), counted as in
  the table. It is listed first in the variables table, cannot be renamed, and
  no column can take the name. It works in LaTeX and in plain text, so
  `y - a\,row` removes a linear drift.
* While the plot's X is "(row number)", `x` means the row number too, so `x` is
  never undefined. When you set X back to a column, `x` is that column again.
  A column you renamed to `x` yourself keeps the name.
* The rows to fit are still chosen in Fit → Range by: Rows. There is no `x10`
  syntax.
* `row = ...` cannot be fitted; the message says to name a column on the left
  of `=`.

Tests:
* `row` in LaTeX and in plain text, as a new column, and in the "Columns:"
  line; it cannot be renamed or taken by a column.
* `x` as the row number for the curve and evaluation, back to the field after
  changing X, and a user's own `x` kept.
* A fit with X = row number, and a fit of `row` refused.
* Total: 273 passed, ruff clean.
