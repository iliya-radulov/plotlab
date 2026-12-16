# Phase 3a report: small fixes and formulas

Two commits: `9af9bbd` (small fixes) and `6ccc30a` (Phase 3a).

## How to run

```bash
cd ~/Documents/plotlab
source .venv/bin/activate
pip install -e ".[dev]"      # once: adds sympy and antlr4-python3-runtime 4.11
plotlab                      # or: python -m plotlab
pytest -q
ruff check . && ruff format --check .
```

## Small fixes (commit 9af9bbd)

* **Grid behind the data.** Every plot now draws grid lines behind the data
  (`ax.set_axisbelow(True)`). Heatmap cells and filled contours cover the grid, and
  lines and markers are drawn over it. I kept the grid on by default, because it
  is still useful on line plots, and it no longer shows through heatmaps.
* **Date ticks on short ranges.** These are now full times: `09:00:41`, or
  `09:00:40.9` below one second. Matplotlib's default was bare seconds
  (`41`, `42`, `40.9`). The date shows at the end of the axis (`2020-Jan-01`).
  I checked 0.05 s, 0.5 s, 5 s, 30 s, 2 min, 5 min, 1 h, 3 days and 400 days.
  Ranges of a day or longer look as before.

## Phase 3a: what works (commit 6ccc30a)

There is a new **Formula** tab next to **Plot** in the left panel.

* **Input.** The formula is LaTeX by default, with "Plain text" in a dropdown.
  The text is parsed 250 ms after you stop typing, or at once on Enter.
* **Preview.** The parsed formula is rendered with matplotlib mathtext next to
  the box, so it shows how SymPy understood it (`\log` is shown as natural log,
  for example). Under the preview, "Columns:" lists which names in the formula
  are columns, such as **x** = Magnetic Field (Oe).
* **Variables.** A table lists "Name in formula" and "Column" for every numeric
  or date column.
  - The plotted X and Y are `x` and `y`. Other columns get an initial plus a
    subscript: `Temperature (K)` becomes `T_em`, `col3` becomes `c_3`, `AV Force`
    becomes `A_f`.
  - Double-click a name to change it. A name must be valid and unique; a bad
    name shows a message and the old name comes back.
  - In LaTeX you can type a known name as `T_em`; it is read as `T_{em}`.
    Plain LaTeX would read `T_em` as T_e times m.
* **Parameters.** Every other name becomes a parameter. Each one has a value
  box, a slider, and editable min and max. Defaults: value 1, range -10 to 10.
  The slider redraws at once. A typed value outside the range widens the range.
  Parameter values are kept while you fix a typo in the formula.
* **Add as plot curve.** The formula is drawn as a dashed overlay on line,
  scatter, line+markers and bar plots. It is evaluated either on every data row
  (sorted by X) or on a dense grid of X with N points (default 1000). The grid
  mode allows only `x` and parameters. On histogram, heatmap and contour plots
  the window says the curve is not drawn.
* **Add as column.** You give the column a name and an optional unit. The new
  column:
  - is listed in `meta.derived_columns` and under "Formula columns", and can be
    removed there;
  - is usable for X, Y, color by and error bars;
  - shows its unit in axis labels;
  - is made again when the import settings change;
  - is dropped when you open another file.
* **Date/time helpers.** These are `hour`, `weekday` (0 = Monday), `dayofyear`
  and `date`. In LaTeX write `\operatorname{hour}(t)`; `\mathrm{...}` and
  `\text{...}` also work. In plain text write `hour(t)`. Zoned times are taken
  in UTC. Using a date column outside a helper gives a clear message.
* **Errors.** These are shown in red under the box: parse error, unsupported
  command, unknown function, use of `__` or `.`, and so on.
  - Division by zero gives NaN, with the count: "3 value(s) are infinite ...".
  - Undefined values, such as the log of a negative number, also give NaN with
    the count.
  - Complex results are refused with a message.
  - If the curve cannot be computed, the data plot stays and the problem is
    shown in the warnings.

### LaTeX forms that fail

These are documented in the README table and each gives a clear message.

| Input | What happens |
|---|---|
| `1.5e3` | SymPy reads it as 1.5·3·e. Write `1.5 \times 10^{3}`, or use plain text. The preview makes this visible. |
| `\sum`, `\int`, `\lim`, `\frac{d}{dx}`, `x!` | Refused. |
| `\pm`, `\mathrm{d}x`, any command not in the list | Refused. Allowed: `\frac \sqrt \sin \cos \tan \arcsin \arccos \arctan \sinh \cosh \tanh \exp \ln \log \cdot \times \left \right \pi`, Greek letters, and `\mathrm`/`\text` inside subscripts. |
| `\operatorname{foo}(x)` | Refused; only the date/time helpers can be written this way. |
| `\infty`, `\sqrt{-1}` | Refused; only finite real values. |
| `y = x = 2`, `x + y = 2`, `x < 2` | Refused; one `=` with a single name on the left. |
| `T_{a b}`, `T_{a+b}` | Refused; subscripts may only contain letters and digits. |
| `A(x+1)` | Works, but means A·(x+1), because there are no user-defined functions. |

These forms work: `y = A \sin(\omega x) + c`, `\frac{\sqrt{M}}{H}`,
`\exp(-x/\tau)`, `T_c`, `T_{max}`, `T_{\mathrm{c}}`, `\ln`, `\log` (natural),
`\log_{10}`, `\sqrt[3]{x}`, `|x|`, `\sin^2(x)`, `e^{-x}`, `\pi`, `\theta_{D}`.

### Why no user text can run as code

* LaTeX is checked against the command whitelist first. Then SymPy's ANTLR
  grammar builds the expression tree; it never calls `eval`.
* Plain text is tokenised with Python's `tokenize` module, which only splits
  text and runs nothing. Anything outside the whitelist is refused before
  SymPy sees it:
  - names: letters, digits and `_`, no `__`, no keywords;
  - plain decimal numbers, plus `+ - * / ^ ** ( ) ,` and one `=`;
  - a name followed by `(` must be a known function.
  Then `parse_expr` runs with `__builtins__ = {}` and a namespace of only SymPy
  number classes and the known functions.
* Every node of the parsed tree must be arithmetic, a power, a number, a symbol
  or a known function. Anything else (Derivative, Integral, factorial, ...) is
  refused.
* Before `lambdify`, every symbol is renamed to `_v0`, `_v1`, ..., so the
  generated code has no user-written names in it.
* A test feeds `__import__("os")...`, `open(...)`, `getattr`, `globals()`,
  `x.__class__`, `lambda`, `breakpoint()`, `compile(...)` and LaTeX
  `\input{...}` and `\write18`. It checks that all are refused, that `open`
  and `__import__("os")` are never called, and that `parse_expr` is never
  even reached.

## Verified by automated tests (249 passed, ruff clean)

* `test_formula.py` (71 tests): every LaTeX form above parses (or fails with
  the expected message) and renders in mathtext; the plain-text whitelist
  rejects 21 attack and typo inputs; the no-code-execution test; generated code
  has no user names; evaluation with parameters; division by zero and undefined
  NaN counts; complex results; date/time helpers; date columns refused outside
  helpers; alias generation (valid, unique, readable back from LaTeX); alias
  validation; known aliases without braces.
* `test_formula_controller.py` (12 tests): aliases follow X/Y and edits;
  acceptance test 4 (A and omega parameters, the curve changes); parameter
  ranges; acceptance test 5 (a bad formula is a warning and the data still
  draws); dense grid; NaN message; add/remove column (unit label, usable as Y);
  columns kept after re-import and dropped for a new file; helpers on the
  Parquet sample; overlay refused on histogram; "Columns:" list.
* `test_gui_smoke.py` (3 new tests, real widgets offscreen): the slider moves
  the curve and the value box updates the slider; five broken formulas give a
  red message, no dialog, and the window keeps drawing; alias edit (good and
  bad), add-as-column appears in the Y list, remove.
* `test_plotting.py` (7 new tests): grid behind heatmap/contour; full times on
  5 short date ranges.
* All aliases for all 13 files in `data/` are valid and read back as
  themselves from their LaTeX form (checked by a script, not a test, because
  `data/` is not committed).

## Checked by hand only

* Offscreen screenshots of the Formula tab with the PPMS file: preview,
  "Columns:" line, sliders, and the dashed curve. I did not launch the real
  (Cocoa) window this time.

## Decisions I made (please check)

1. **Aliases cover numeric and date columns only.** Text columns cannot be used
   in a formula, so they are not listed.
2. **Aliases can shadow a parameter name you have in mind.** In the PPMS file,
   `Motor Status (code)` gets `M_s`, so `M_s \tanh(x/H_0)` uses that column
   instead of a parameter. The "Columns:" line under the preview shows this
   (`M_s = Motor Status (code)`). Rename the alias, or use another name such as
   `M_{sat}`.
3. **x and y follow the plot.** Changing the plotted X or Y changes which
   columns `x` and `y` mean, and the formula is evaluated again. Edited aliases
   are kept.
4. **The left side of `=` is only a label.** It is not used for anything, and
   `y = ...` does not overwrite a column.
5. **`\log` is the natural log**, as in SymPy and mathematics. Use `\log_{10}`.
6. **Formula columns are not saved yet.** They last as long as the file is
   open. Saving goes with the session in Phase 4, and the CSV export of derived
   columns comes then too.
7. **The parameter slider is linear** over min to max. There is no log slider
   yet. Type the value for very small numbers, or set a narrow range.

## Not done yet

* Phase 3b (fit). I am doing that next, in the same thread.
* Exporting formula columns, which comes with Phase 4 export.

## git log --oneline

```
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
249 passed in 3.6s
ruff check: All checks passed!   ruff format --check: 37 files already formatted
```
