"""The Fit tab's logic, without Qt: fit the formula of the Formula tab to the data.

Fitted parameters, start values (the parameter values of the Formula tab), bounds and
the X range are chosen here; :func:`plotlab.fit.fit` does the work.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import matplotlib.dates as mdates
import numpy as np
import pandas as pd

from plotlab.fit import FitResult, fit
from plotlab.formula import FormulaError, evaluate
from plotlab.gui.formula_controller import ROW, column_values, dense_grid
from plotlab.plotting import Overlay

if TYPE_CHECKING:
    from plotlab.gui.controller import PlotController

NO_BOUNDS = (-np.inf, np.inf)


@dataclass
class FitController:
    ctl: PlotController
    fixed: set[str] = field(default_factory=set)  # parameters NOT fitted
    bounds: dict[str, tuple[float, float]] = field(default_factory=dict)
    range_by: str = "x"  # "x": X min/max; "rows": first/last row
    x_range: tuple[object, object] = (None, None)  # in X units (number or datetime64)
    row_range: tuple[int | None, int | None] = (None, None)  # 1-based, both included
    show_fit: bool = True
    show_residuals: bool = False
    result: FitResult | None = None
    target: str | None = None  # the column that was fitted
    _key: tuple | None = None  # what the result was made for

    # ------------------------------------------------------------ settings

    @property
    def fc(self):
        return self.ctl.formula

    def parameter_names(self) -> list[str]:
        return self.fc.parameter_names()

    def fit_names(self) -> list[str]:
        return [n for n in self.parameter_names() if n not in self.fixed]

    def set_fitted(self, name: str, fitted: bool) -> None:
        (self.fixed.discard if fitted else self.fixed.add)(name)

    def set_bounds(self, name: str, lo: float | None, hi: float | None) -> None:
        lo = -np.inf if lo is None else float(lo)
        hi = np.inf if hi is None else float(hi)
        if np.isnan(lo) or np.isnan(hi) or not lo < hi:
            raise FormulaError(f"The bounds of {name} must have min < max.")
        self.bounds[name] = (lo, hi)

    def set_range(self, lo, hi) -> None:
        """X range of the fit; None = open end. Numbers, or dates for a date X."""
        lo, hi = self._x_value(lo), self._x_value(hi)
        if lo is not None and hi is not None and not lo < hi:
            raise FormulaError("The fit range needs X min < X max.")
        self.x_range = (lo, hi)

    def set_range_by(self, by: str) -> None:
        if by not in ("x", "rows"):
            raise FormulaError(f"Unknown fit range type {by!r}.")
        self.range_by = by

    def set_row_range(self, first, last) -> None:
        """Rows of the fit, counted from 1 as in the table and the row-number axis."""
        first, last = self._row(first, "First row"), self._row(last, "Last row")
        if first is not None and last is not None and first > last:
            raise FormulaError("The fit range needs first row <= last row.")
        self.row_range = (first, last)

    def _row(self, v, what: str) -> int | None:
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        try:
            f = float(v)
        except ValueError:
            raise FormulaError(f"{what}: {v!r} is not a row number.") from None
        if not f.is_integer() or f < 1:
            raise FormulaError(f"{what}: {v!r} is not a row number (1, 2, 3, ...).")
        n = len(self.ctl.loaded.data) if self.ctl.loaded is not None else None
        if n is not None and f > n:
            raise FormulaError(f"{what}: the file has only {n} rows.")
        return int(f)

    def clear_range(self) -> None:
        self.x_range = (None, None)
        self.row_range = (None, None)

    def range_from_view(self, xlim: tuple[float, float]) -> None:
        """Use the visible X range of the plot (after zooming) as the fit range.

        For a range by rows this needs the row number on X."""
        if self.range_by == "rows":
            if self.ctl.spec.x is not None:
                raise FormulaError(
                    "To pick rows by zooming, choose X = (row number) in the Plot tab, "
                    "or type the first and last row."
                )
            n = len(self.ctl.loaded.data)
            lo, hi = sorted(xlim)
            first, last = max(1, int(np.ceil(lo))), min(n, int(np.floor(hi)))
            if first > last:
                raise FormulaError("No rows are visible.")
            self.row_range = (first, last)
            return
        lo, hi = sorted(xlim)
        if self._x_is_date():
            lo, hi = (
                np.datetime64(mdates.num2date(v).replace(tzinfo=None), "ns") for v in (lo, hi)
            )
        self.set_range(lo, hi)

    def _x_is_date(self) -> bool:
        x = self.ctl.spec.x
        return x is not None and pd.api.types.is_datetime64_any_dtype(self.ctl.loaded.data[x])

    def _x_value(self, v):
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        if self.ctl.loaded is not None and self._x_is_date():
            try:
                ts = pd.Timestamp(v)
            except (ValueError, TypeError):
                raise FormulaError(f"{v!r} is not a date/time.") from None
            if ts.tzinfo is not None:
                ts = ts.tz_convert("UTC").tz_localize(None)
            return ts.to_datetime64().astype("datetime64[ns]")
        try:
            out = float(str(v).replace(",", ".")) if isinstance(v, str) else float(v)
        except ValueError:
            raise FormulaError(f"{v!r} is not a number.") from None
        if not np.isfinite(out):
            raise FormulaError("The fit range must be finite.")
        return out

    def range_text(self) -> tuple[str, str]:
        values = self.row_range if self.range_by == "rows" else self.x_range
        return tuple("" if v is None else _fmt(v) for v in values)

    def range_summary(self) -> str:
        """For a range by rows: which X values those rows cover."""
        if self.range_by != "rows" or self.ctl.loaded is None:
            return ""
        n = len(self.ctl.loaded.data)
        first, last = self.row_range
        first, last = first or 1, last or n
        x = self.x_values()[first - 1 : last]
        if np.issubdtype(x.dtype, np.datetime64):
            x = x[~np.isnat(x)]
        else:
            x = x[np.isfinite(x)]
        text = f"Rows {first} to {last} of {n}"
        if len(x) and self.ctl.spec.x is not None:
            text += f"; X from {_fmt(x[0])} to {_fmt(x[-1])}"
            text += f" (min {_fmt(x.min())}, max {_fmt(x.max())})"
        return text + "."

    def set_range_text(self, lo: str, hi: str) -> None:
        """From the two range boxes of the Fit tab (X or rows, as chosen)."""
        if self.range_by == "rows":
            self.set_row_range(lo, hi)
        else:
            self.set_range(lo, hi)

    # ------------------------------------------------------------ fitting

    def x_values(self) -> np.ndarray:
        df = self.ctl.loaded.data
        x = self.ctl.spec.x
        return column_values(df[x], "X") if x else np.arange(1, len(df) + 1, dtype=float)

    def target_column(self) -> str:
        """The fitted column: the left side of ``name = ...`` if it is a column, else Y."""
        f = self.fc.parsed
        aliases = self.fc.aliases()
        if f is not None and f.target in aliases:
            if aliases[f.target] == ROW:
                raise FormulaError("The row number cannot be fitted; name a column left of '='.")
            return aliases[f.target]
        if not self.ctl.spec.ys:
            raise FormulaError("Choose a Y column to fit.")
        return self.ctl.spec.ys[0]

    def run(self) -> FitResult:
        """Fit; the result (also a failed one) is kept in ``result``."""
        try:
            self.result = self._run()
        except FormulaError as e:
            self.result = FitResult(False, str(e))
        self._key = self._current_key() if self.result.ok else None
        return self.result

    def _run(self) -> FitResult:
        fc = self.fc
        f = fc._require()
        aliases = fc.aliases()
        target = self.target_column()
        self.target = target
        target_alias = next((a for a, c in aliases.items() if c == target), None)
        if target_alias in f.names:
            raise FormulaError(
                f"The formula uses {target_alias} ({target}), the column being fitted. "
                "Fit a formula of the other columns."
            )
        df = self.ctl.loaded.data
        y = column_values(df[target], "the fitted column")
        if np.issubdtype(y.dtype, np.datetime64):
            raise FormulaError("Cannot fit a date/time column.")
        mask = np.ones(len(df), dtype=bool)
        lo, hi = self.x_range if self.range_by == "x" else (None, None)
        if self.range_by == "rows":
            first, last = self.row_range
            rows = np.arange(1, len(df) + 1)
            if first is not None:
                mask &= rows >= first
            if last is not None:
                mask &= rows <= last
        if lo is not None or hi is not None:
            x = self.x_values()
            if lo is not None:
                mask &= x >= lo
            if hi is not None:
                mask &= x <= hi
        return fit(
            f,
            fc._arrays(f, aliases),
            y,
            fc.param_values(),
            self.fit_names(),
            {n: self.bounds.get(n, NO_BOUNDS) for n in self.fit_names()},
            mask,
        )

    def _current_key(self) -> tuple:
        fc = self.fc
        return (fc.text, fc.mode, id(self.ctl.loaded), self.ctl.spec.x, tuple(fc.aliases().items()))

    def current_result(self) -> FitResult | None:
        """The last successful fit, if it still belongs to this formula, file and X."""
        r = self.result
        if r is None or not r.ok or self._key != self._current_key():
            return None
        return r

    def apply_values(self) -> None:
        """Copy the fitted values into the parameters of the Formula tab."""
        r = self.current_result()
        if r is None:
            raise FormulaError("There is no fit result for this formula.")
        for name in r.fitted:
            self.fc.set_param(name, r.values[name])

    # ------------------------------------------------------------ drawing

    def curve(self) -> Overlay | None:
        r = self.current_result()
        if r is None or not self.show_fit:
            return None
        fc, f = self.fc, self.fc.parsed
        x = self.x_values()
        used = x[r.mask]
        xa = fc.x_alias()
        only_x = all(n == xa or n not in fc.aliases() for n in f.names)
        label = f"fit: {self.target}"
        if only_x and self.ctl.spec.x is not None:  # smooth curve over the fit range
            grid = dense_grid(used, fc.grid_points)
            ev = evaluate(f, {xa: grid} if xa else {}, r.values, n=len(grid))
            return Overlay(grid, ev.values, label, linestyle="--", linewidth=2.2)
        order = np.argsort(used, kind="stable")
        return Overlay(used[order], r.y_fit[r.mask][order], label, linestyle="--", linewidth=2.2)

    def residual_curve(self) -> Overlay | None:
        r = self.current_result()
        if r is None or not self.show_residuals:
            return None
        x = self.x_values()
        return Overlay(x[r.mask], r.residuals[r.mask], "Residual", linestyle="", marker=".")


def _fmt(v) -> str:
    if isinstance(v, np.datetime64):
        return str(pd.Timestamp(v))
    if isinstance(v, int | np.integer):
        return str(v)
    if isinstance(v, np.floating):
        v = float(v)
    return f"{v:g}"
