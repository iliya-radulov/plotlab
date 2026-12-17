"""The formula panel's logic, without Qt: aliases, parameters, curve and new columns.

It belongs to a :class:`~plotlab.gui.controller.PlotController` and works on its
loaded data. Parsing and evaluation are in :mod:`plotlab.formula`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from plotlab import formula as fm
from plotlab.formula import Formula, FormulaError
from plotlab.plotting import Overlay

if TYPE_CHECKING:
    from plotlab.gui.controller import PlotController

# The built-in variable "row": the row number, 1, 2, 3, ... (as in the table and
# the "(row number)" X axis). ROW stands for it where a column name is expected.
ROW = "(row number)"
ROW_ALIAS = "row"

DEFAULT_VALUE = 1.0
DEFAULT_RANGE = (-10.0, 10.0)
GRID_POINTS = 1000


@dataclass
class Parameter:
    name: str
    value: float = DEFAULT_VALUE
    lo: float = DEFAULT_RANGE[0]
    hi: float = DEFAULT_RANGE[1]


@dataclass
class FormulaColumn:
    """A column made from a formula; re-made when the file is re-read."""

    name: str
    unit: str
    text: str
    mode: str
    params: dict[str, float]
    aliases: dict[str, str]  # alias -> column, as when it was made


@dataclass
class FormulaController:
    ctl: PlotController
    text: str = ""
    mode: str = "latex"  # "latex" or "text"
    parsed: Formula | None = None
    error: str | None = None
    messages: list[str] = field(default_factory=list)  # from the last evaluation
    alias_edits: dict[str, str] = field(default_factory=dict)  # column -> alias
    params: dict[str, Parameter] = field(default_factory=dict)
    show_curve: bool = False
    on_grid: bool = False  # False: evaluate on the data rows; True: dense grid of X
    grid_points: int = GRID_POINTS
    columns_made: list[FormulaColumn] = field(default_factory=list)

    # ------------------------------------------------------------ formula text

    def set_formula(self, text: str, mode: str | None = None) -> Formula | None:
        """Parse; on failure ``error`` says why and the previous parameters stay."""
        self.text = text
        if mode is not None:
            self.mode = mode
        self.messages = []
        if not text.strip():
            self.parsed, self.error = None, None
            return None
        try:
            self.parsed = fm.parse(text, self.mode, names=self.aliases())
        except FormulaError as e:
            self.parsed, self.error = None, str(e)
            return None
        self.error = None
        for name in self.parameter_names():
            self.params.setdefault(name, Parameter(name))
        return self.parsed

    def refresh(self) -> None:
        """Parse again: the aliases change when the plotted X or Y changes."""
        if self.text.strip():
            self.set_formula(self.text)

    def preview_latex(self) -> str | None:
        return self.parsed.latex() if self.parsed is not None else None

    # ------------------------------------------------------------ aliases

    def aliases(self) -> dict[str, str]:
        """alias -> column for the numeric and date columns (plotted X and Y: x and y).

        ``row`` is always the row number (1, 2, 3, ...); while the plot's X is the row
        number, ``x`` is the row number too.
        """
        spec = self.ctl.spec
        y = spec.ys[0] if spec.ys else None
        cols = self.ctl.plottable_columns()
        keep = {c: a for c, a in self.alias_edits.items() if a != ROW_ALIAS}
        reserved = {ROW_ALIAS: ROW}
        if spec.x is None and "x" not in keep.values():
            reserved["x"] = ROW
        return fm.make_aliases(cols, x=spec.x, y=y, keep=keep, reserved=reserved)

    def set_alias(self, column: str, alias: str) -> None:
        alias = alias.strip()
        if column == ROW:
            raise FormulaError("The row number is always called row; it cannot be renamed.")
        if alias == ROW_ALIAS:
            raise FormulaError(
                "row is the built-in row number (1, 2, 3, ...); choose another name."
            )
        current = self.aliases()
        if current.get(alias) == ROW:  # x = row number only while no column has x
            del current[alias]
        fm.check_alias(alias, column, current)
        self.alias_edits[column] = alias
        if self.parsed is not None:  # a name may have moved between alias and parameter
            self.set_formula(self.text)

    # ------------------------------------------------------------ parameters

    def parameter_names(self) -> list[str]:
        if self.parsed is None:
            return []
        return self.parsed.parameters(self.aliases())

    def used_columns(self) -> list[tuple[str, str]]:
        """(alias, column) for the names of the formula that are columns."""
        if self.parsed is None:
            return []
        aliases = self.aliases()
        return [(n, aliases[n]) for n in self.parsed.names if n in aliases]

    def parameters(self) -> list[Parameter]:
        return [self.params[n] for n in self.parameter_names() if n in self.params]

    def set_param(
        self,
        name: str,
        value: float | None = None,
        lo: float | None = None,
        hi: float | None = None,
    ) -> Parameter:
        p = self.params.setdefault(name, Parameter(name))
        new_lo = p.lo if lo is None else float(lo)
        new_hi = p.hi if hi is None else float(hi)
        if not (np.isfinite(new_lo) and np.isfinite(new_hi)) or new_lo >= new_hi:
            raise FormulaError(f"The range of {name} must have min < max.")
        p.lo, p.hi = new_lo, new_hi
        if value is not None:
            v = float(value)
            if not np.isfinite(v):
                raise FormulaError(f"{name} must be a finite number.")
            p.value = v
            p.lo, p.hi = min(p.lo, v), max(p.hi, v)  # the range follows a typed value
        return p

    def param_values(self) -> dict[str, float]:
        return {p.name: p.value for p in self.parameters()}

    # ------------------------------------------------------------ evaluation

    def _arrays(self, formula: Formula, aliases: dict[str, str]) -> dict[str, np.ndarray]:
        df = self.ctl.loaded.data
        out = {}
        for name in formula.names:
            col = aliases.get(name)
            if col is None:
                continue
            if col == ROW:
                out[name] = np.arange(1, len(df) + 1, dtype=float)
                continue
            if col not in df.columns:
                raise FormulaError(f"Column {col!r} (alias {name}) is not in the data.")
            out[name] = column_values(df[col], name)
        return out

    def evaluate_rows(self) -> np.ndarray:
        """The formula on every row of the data. Raises FormulaError."""
        f = self._require()
        res = fm.evaluate(
            f, self._arrays(f, self.aliases()), self.param_values(), n=len(self.ctl.loaded.data)
        )
        self.messages = res.messages
        return res.values

    def _require(self) -> Formula:
        if self.ctl.loaded is None:
            raise FormulaError("Open a file first.")
        if self.parsed is None:
            raise FormulaError(self.error or "Type a formula.")
        return self.parsed

    def x_alias(self) -> str | None:
        x = self.ctl.spec.x if self.ctl.spec.x is not None else ROW
        for a, c in self.aliases().items():
            if c == x:
                return a
        return None

    def curve(self) -> Overlay | None:
        """The formula as a curve against the plotted X (None if it is switched off)."""
        if not self.show_curve or (self.parsed is None and self.error is None):
            return None  # switched off, or no formula typed yet
        f = self._require()
        spec = self.ctl.spec
        df = self.ctl.loaded.data
        label = curve_label(f)
        if not self.on_grid:
            y = self.evaluate_rows()
            x = column_values(df[spec.x], "X") if spec.x else np.arange(1, len(df) + 1.0)
            if np.issubdtype(np.asarray(y).dtype, np.datetime64):
                raise FormulaError("The formula gives dates; it cannot be drawn as a curve.")
            order = _plot_order(x)
            return Overlay(x[order], y[order], label, linestyle=":", linewidth=1.8)
        grid, values = self.grid_values()
        return Overlay(grid, values, label, linestyle=":", linewidth=1.8)

    def grid_values(self) -> tuple[np.ndarray, np.ndarray]:
        """The formula on ``grid_points`` evenly spaced X values over the X column's range."""
        f = self._require()
        spec = self.ctl.spec
        df = self.ctl.loaded.data
        if spec.x is None:
            raise FormulaError("A dense grid needs an X column (not the row number).")
        xa = self.x_alias()
        others = [n for n in f.names if n in self.aliases() and n != xa]
        if others:
            raise FormulaError(
                f"On a dense grid the formula can only use {xa} (the X column) and parameters; "
                f"it also uses {', '.join(others)}. Choose 'data X' instead."
            )
        x_data = column_values(df[spec.x], "X")
        grid = dense_grid(x_data, self.grid_points)
        res = fm.evaluate(f, {xa: grid} if xa else {}, self.param_values(), n=len(grid))
        self.messages = res.messages
        return grid, res.values

    # ------------------------------------------------------------ new columns

    def add_column(self, name: str, unit: str = "") -> list[str]:
        """Add the formula as a derived column; returns messages (NaN counts)."""
        name, unit = name.strip(), unit.strip()
        if not name:
            raise FormulaError("Give the new column a name.")
        loaded = self.ctl.loaded
        if loaded is None:
            raise FormulaError("Open a file first.")
        if name in loaded.data.columns:
            raise FormulaError(f"A column called {name!r} already exists.")
        values = self.evaluate_rows()
        _insert(loaded, name, unit, values)
        self.columns_made.append(
            FormulaColumn(
                name, unit, self.text, self.mode, self.param_values(), dict(self.aliases())
            )
        )
        return list(self.messages)

    def remove_column(self, name: str) -> None:
        loaded = self.ctl.loaded
        self.columns_made = [c for c in self.columns_made if c.name != name]
        if loaded is not None and name in loaded.data.columns:
            del loaded.data[name]
            loaded.meta.derived_columns = [c for c in loaded.meta.derived_columns if c != name]
            loaded.meta.units.pop(name, None)

    def reapply_columns(self) -> list[str]:
        """After the file was re-read: make the formula columns again."""
        warnings = []
        loaded = self.ctl.loaded
        for c in self.columns_made:
            try:
                f = fm.parse(c.text, c.mode, names=c.aliases)
                arrays = self._arrays(f, c.aliases)
                res = fm.evaluate(f, arrays, c.params, n=len(loaded.data))
            except FormulaError as e:
                warnings.append(f"Formula column {c.name!r} could not be made again: {e}")
                continue
            if c.name not in loaded.data.columns:
                _insert(loaded, c.name, c.unit, res.values)
        return warnings

    def forget_file(self) -> None:
        """A different file was opened: its formula columns and alias edits go."""
        self.columns_made = []
        self.alias_edits = {}
        if self.parsed is not None:
            self.set_formula(self.text)


# ---------------------------------------------------------------- helpers


def column_values(s: pd.Series, name: str) -> np.ndarray:
    """Numbers as float, dates as UTC-naive datetime64; text is refused."""
    if isinstance(s.dtype, pd.DatetimeTZDtype):
        s = s.dt.tz_convert("UTC").dt.tz_localize(None)
    if pd.api.types.is_datetime64_any_dtype(s):
        return s.to_numpy(dtype="datetime64[ns]")
    if pd.api.types.is_bool_dtype(s) or pd.api.types.is_numeric_dtype(s):
        return s.to_numpy(dtype=float, na_value=np.nan)
    raise FormulaError(f"{name} refers to the text column {s.name!r}; formulas need numbers.")


def dense_grid(x: np.ndarray, n: int) -> np.ndarray:
    if np.issubdtype(x.dtype, np.datetime64):
        v = x[~np.isnat(x)].astype("int64")
        if len(v) == 0:
            raise FormulaError("The X column has no values.")
        return np.linspace(v.min(), v.max(), n).astype("int64").astype("datetime64[ns]")
    v = x[np.isfinite(x)]
    if len(v) == 0:
        raise FormulaError("The X column has no values.")
    return np.linspace(v.min(), v.max(), n)


def _plot_order(x: np.ndarray) -> np.ndarray:
    """Sort by X so the formula curve is a line, not a scribble (data mode)."""
    if np.issubdtype(x.dtype, np.datetime64):
        return np.argsort(x, kind="stable")
    return np.argsort(np.where(np.isfinite(x), x, np.inf), kind="stable")


def curve_label(f: Formula) -> str:
    latex = f.latex()
    return f"${latex}$" if _mathtext_ok(latex) else f.text


@lru_cache(maxsize=256)
def _mathtext_ok(latex: str) -> bool:
    return fm.render_latex_png(latex, dpi=30) is not None


def _insert(loaded, name: str, unit: str, values: np.ndarray) -> None:
    loaded.data[name] = values
    loaded.meta.derived_columns.append(name)
    if unit:
        loaded.meta.units[name] = unit
