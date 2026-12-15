"""Plotting without a window: draw a :class:`PlotSpec` onto a matplotlib Figure.

One function per plot type, registered in :data:`PLOT_TYPES`. A new type is a
function ``(ax, curves, spec) -> list[str]`` (it returns warnings) plus one line
in the dict. Everything here works with a plain ``matplotlib.figure.Figure``, so
it is tested without Qt.

Large data: line / scatter / line+markers curves with more than
:data:`MAX_DISPLAY_POINTS` points in total are thinned for display only, keeping
the minimum and maximum of every chunk (the envelope). The DataFrame is never
changed.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass, field, fields, replace
from typing import Any

import matplotlib.dates as mdates
import numpy as np
import pandas as pd
from matplotlib.axes import Axes
from matplotlib.collections import LineCollection
from matplotlib.figure import Figure
from matplotlib.ticker import ScalarFormatter

MAX_DISPLAY_POINTS = 200_000

# PlotSpec fields that say which column goes where (remembered per file pattern).
MAPPING_FIELDS = ("x", "ys", "color_by")


@dataclass(frozen=True)
class PlotSpec:
    """Everything needed to draw one plot from one table."""

    plot_type: str = "line"
    x: str | None = None
    ys: tuple[str, ...] = ()
    color_by: str | None = None
    title: str = ""
    xlabel: str = ""  # "" -> column name with unit
    ylabel: str = ""  # "" -> the Y column (with unit) if there is one, else blank
    xlog: bool = False
    ylog: bool = False
    xlim: tuple[float | None, float | None] = (None, None)
    ylim: tuple[float | None, float | None] = (None, None)
    grid: bool = True
    legend: bool = True

    def with_changes(self, **changes: Any) -> PlotSpec:
        return replace(self, **changes)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        for k in ("ys", "xlim", "ylim"):
            d[k] = list(d[k])
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> PlotSpec:
        known = {f.name for f in fields(cls)}
        d = {k: v for k, v in d.items() if k in known}
        for k in ("ys", "xlim", "ylim"):
            if k in d:
                d[k] = tuple(d[k])
        return cls(**d)


@dataclass
class Curve:
    """One Y column ready to draw (already downsampled if needed)."""

    label: str
    x: np.ndarray | None
    y: np.ndarray
    c: np.ndarray | None = None  # values of the color-by column
    c_label: str = ""  # its label (with unit), for the colorbar


@dataclass
class RenderResult:
    n_points: int = 0  # points in the selected data
    n_shown: int = 0  # points actually drawn
    warnings: list[str] = field(default_factory=list)

    @property
    def downsampled(self) -> bool:
        return self.n_shown < self.n_points

    def status(self) -> str:
        if self.downsampled:
            return (
                f"Showing {self.n_shown:,} of {self.n_points:,} points "
                "(min/max envelope, display only; the data is not changed)."
            )
        return f"{self.n_points:,} points."


# ---------------------------------------------------------------- plot types


def _colorable(spec: PlotSpec, curves: list[Curve]) -> bool:
    return spec.color_by is not None and any(c.c is not None for c in curves)


def plot_line(ax: Axes, curves: list[Curve], spec: PlotSpec) -> list[str]:
    if not _colorable(spec, curves):
        for c in curves:
            ax.plot(c.x, c.y, label=c.label)
        return []
    norm = _color_norm(curves)
    lc = None
    for c in curves:
        x = _as_float(c.x)
        pts = np.column_stack([x, c.y]).reshape(-1, 1, 2)
        segs = np.concatenate([pts[:-1], pts[1:]], axis=1)
        lc = LineCollection(segs, cmap="viridis", norm=norm, label=c.label)
        lc.set_array(c.c[:-1])
        ax.add_collection(lc)
    ax.autoscale_view()
    if curves and curves[0].x is not None and _is_datetime(curves[0].x):
        ax.xaxis_date()
    if lc is not None:
        _colorbar(ax, lc, curves)
    return []


def plot_scatter(ax: Axes, curves: list[Curve], spec: PlotSpec) -> list[str]:
    return _scatter(ax, curves, spec, line=False)


def plot_line_markers(ax: Axes, curves: list[Curve], spec: PlotSpec) -> list[str]:
    return _scatter(ax, curves, spec, line=True)


def _scatter(ax: Axes, curves: list[Curve], spec: PlotSpec, line: bool) -> list[str]:
    colored = _colorable(spec, curves)
    norm = _color_norm(curves) if colored else None
    sc = None
    for c in curves:
        if line:
            (ln,) = ax.plot(c.x, c.y, "-", linewidth=1, label=None if colored else c.label)
            if not colored:
                ln.set_marker("o")
                ln.set_markersize(3)
                continue
            ln.set_color("0.6")
        if colored:
            sc = ax.scatter(c.x, c.y, c=c.c, s=9, cmap="viridis", norm=norm, label=c.label)
        else:
            ax.scatter(c.x, c.y, s=9, label=c.label)
    if sc is not None:
        _colorbar(ax, sc, curves)
    return []


def _colorbar(ax: Axes, mappable, curves: list[Curve]) -> None:
    cb = ax.figure.colorbar(mappable, ax=ax, label=curves[0].c_label)
    _plain_numbers(cb.ax.yaxis)


# Plain numbers between 1e-4 and 1e10 (time stamps such as 3900000000 included);
# outside that range the axis shows a power of ten. Never an offset ("+3.956e9").
PLAIN_POWER_LIMITS = (-4, 10)


def _plain_numbers(axis) -> None:
    fmt = axis.get_major_formatter()
    if isinstance(fmt, ScalarFormatter):
        fmt.set_useOffset(False)
        fmt.set_powerlimits(PLAIN_POWER_LIMITS)


def plot_histogram(ax: Axes, curves: list[Curve], spec: PlotSpec) -> list[str]:
    warnings = []
    c = curves[0]
    values = c.y[np.isfinite(c.y)]
    ax.hist(values, bins="auto", label=c.label)
    if len(curves) > 1:
        warnings.append(f"Histogram shows one column: {c.label}. The other Y columns are ignored.")
    if spec.color_by:
        warnings.append("Color by is not used for histograms.")
    return warnings


def plot_bar(ax: Axes, curves: list[Curve], spec: PlotSpec) -> list[str]:
    warnings = []
    n = len(curves)
    x0 = curves[0].x
    if x0 is None or not (_is_numeric(x0) or _is_datetime(x0)):
        # categories (text): bars at 0, 1, 2, ... with the text as tick labels
        labels = [str(v) for v in (x0 if x0 is not None else range(len(curves[0].y)))]
        base = np.arange(len(labels), dtype=float)
        step = 1.0
        ax.set_xticks(base, labels, rotation=90 if len(labels) > 12 else 0)
    else:
        base = _as_float(x0)
        diffs = np.diff(np.unique(base[np.isfinite(base)]))
        step = float(np.min(diffs)) if len(diffs) else 1.0
        if _is_datetime(x0):
            ax.xaxis_date()
    width = 0.8 * step / n
    for i, c in enumerate(curves):
        ax.bar(base + (i - (n - 1) / 2) * width, c.y, width=width, label=c.label)
    if len(base) > 2000:
        warnings.append(f"{len(base):,} bars: a bar chart of this size is slow and hard to read.")
    if spec.color_by:
        warnings.append("Color by is not used for bar charts.")
    return warnings


PlotFunc = Callable[[Axes, list[Curve], PlotSpec], list[str]]

# name shown in the GUI -> function. Order = order in the plot-type list.
PLOT_TYPES: dict[str, PlotFunc] = {
    "line": plot_line,
    "scatter": plot_scatter,
    "line+markers": plot_line_markers,
    "histogram": plot_histogram,
    "bar": plot_bar,
}

# Types that are thinned when they have too many points.
DOWNSAMPLED_TYPES = {"line", "scatter", "line+markers"}
# Types that do not use the X column.
NO_X_TYPES = {"histogram"}


# ---------------------------------------------------------------- render


def render(
    fig: Figure,
    df: pd.DataFrame,
    spec: PlotSpec,
    label: Callable[[str], str] = str,
    max_points: int = MAX_DISPLAY_POINTS,
) -> RenderResult:
    """Clear ``fig`` and draw ``spec``. ``label(col)`` gives axis labels with units."""
    fig.clear()
    ax = fig.add_subplot(111)
    result = RenderResult()

    if spec.plot_type not in PLOT_TYPES:
        raise ValueError(f"Unknown plot type {spec.plot_type!r}.")
    missing = [c for c in (spec.x, spec.color_by, *spec.ys) if c and c not in df.columns]
    if missing:
        raise ValueError(f"Column(s) not in the data: {', '.join(missing)}.")
    if not spec.ys:
        ax.text(0.5, 0.5, "Choose at least one Y column", ha="center", va="center")
        ax.set_axis_off()
        result.warnings.append("No Y column selected.")
        return result

    uses_x = spec.plot_type not in NO_X_TYPES and spec.x is not None
    curves, skipped = _make_curves(df, spec, label, uses_x)
    result.warnings += skipped
    if not curves:
        ax.text(0.5, 0.5, "Nothing to plot", ha="center", va="center")
        ax.set_axis_off()
        return result

    result.n_points = sum(len(c.y) for c in curves)
    if spec.plot_type in DOWNSAMPLED_TYPES and result.n_points > max_points:
        per_curve = max(2, max_points // len(curves))
        curves = [_downsample_curve(c, per_curve) for c in curves]
    result.n_shown = sum(len(c.y) for c in curves)
    if spec.plot_type == "histogram":
        result.n_points = result.n_shown = len(curves[0].y)

    result.warnings += PLOT_TYPES[spec.plot_type](ax, curves, spec)
    _apply_axes(ax, spec, df, label, curves, uses_x, result)
    return result


def _make_curves(
    df: pd.DataFrame, spec: PlotSpec, label: Callable[[str], str], uses_x: bool
) -> tuple[list[Curve], list[str]]:
    warnings: list[str] = []
    if uses_x:
        x_all = _values(df[spec.x])
    elif spec.plot_type in NO_X_TYPES:
        x_all = None
    else:
        x_all = np.arange(1, len(df) + 1, dtype=float)  # no X column: row number
    c_all = None
    if spec.color_by:
        c_all = _values(df[spec.color_by])
        if not (_is_numeric(c_all) or _is_datetime(c_all)):
            warnings.append(f"Color by {spec.color_by!r} is not numeric; it is not used.")
            c_all = None
        else:
            c_all = _as_float(c_all)
    curves = []
    for col in spec.ys:
        y = _values(df[col])
        if not _is_numeric(y):
            warnings.append(f"{col!r} is not numeric and was skipped.")
            continue
        y = y.astype(float)
        keep = np.isfinite(y)
        if x_all is not None and (_is_numeric(x_all) or _is_datetime(x_all)):
            keep &= ~pd.isna(x_all)
        if c_all is not None:
            keep &= np.isfinite(c_all)
        x = x_all[keep] if x_all is not None else None
        c = c_all[keep] if c_all is not None else None
        if not keep.any():
            warnings.append(f"{col!r} has no values to plot.")
            continue
        c_label = label(spec.color_by) if c is not None and spec.color_by else ""
        curves.append(Curve(label(col), x, y[keep], c, c_label))
    return curves, warnings


def _apply_axes(
    ax: Axes,
    spec: PlotSpec,
    df: pd.DataFrame,
    label: Callable[[str], str],
    curves: list[Curve],
    uses_x: bool,
    result: RenderResult,
) -> None:
    if spec.plot_type == "histogram":
        auto_x, auto_y = curves[0].label, "Count"
    else:
        auto_x = label(spec.x) if uses_x and spec.x else "Row"
        if uses_x and spec.x and _tz_name(df[spec.x]):
            auto_x += f" [{_tz_name(df[spec.x])}]"
        auto_y = curves[0].label if len(curves) == 1 else ""
    ax.set_xlabel(spec.xlabel or auto_x)
    ax.set_ylabel(spec.ylabel or auto_y)
    if spec.title:
        ax.set_title(spec.title)

    x0 = curves[0].x
    if x0 is not None and _is_datetime(x0) and spec.plot_type != "histogram":
        locator = mdates.AutoDateLocator()
        ax.xaxis.set_major_locator(locator)
        ax.xaxis.set_major_formatter(mdates.ConciseDateFormatter(locator))

    for axis, log in (("x", spec.xlog), ("y", spec.ylog)):
        if not log:
            continue
        data = _log_axis_data(curves, axis, spec.plot_type)
        if data is not None and not (data > 0).any():
            result.warnings.append(f"Log scale on {axis}: no positive values; kept linear.")
            continue
        if data is not None and (data <= 0).any():
            result.warnings.append(f"Log scale on {axis}: values <= 0 are not shown.")
        (ax.set_xscale if axis == "x" else ax.set_yscale)("log")

    for axis in (ax.xaxis, ax.yaxis):
        _plain_numbers(axis)

    if any(v is not None for v in spec.xlim):
        ax.set_xlim(*spec.xlim)
    if any(v is not None for v in spec.ylim):
        ax.set_ylim(*spec.ylim)
    ax.grid(spec.grid)
    if spec.legend and ax.get_legend_handles_labels()[0]:
        ax.legend()


def _log_axis_data(curves: list[Curve], axis: str, plot_type: str) -> np.ndarray | None:
    if plot_type == "histogram":
        return np.concatenate([c.y for c in curves[:1]]) if axis == "x" else None
    if axis == "y":
        return np.concatenate([c.y for c in curves])
    xs = [c.x for c in curves if c.x is not None]
    if not xs or not _is_numeric(xs[0]):
        return None
    return np.concatenate([x.astype(float) for x in xs])


# ---------------------------------------------------------------- downsampling


def minmax_indices(y: np.ndarray, n_out: int) -> np.ndarray:
    """Indices that keep the min and max of ``y`` in each of ``n_out // 2`` chunks.

    The result is sorted, so the drawing order (and the shape of a time series)
    is kept. The global minimum and maximum are always included.
    """
    n = len(y)
    if n <= n_out:
        return np.arange(n)
    n_chunks = max(1, n_out // 2)
    edges = np.linspace(0, n, n_chunks + 1).astype(int)
    idx = []
    for a, b in zip(edges[:-1], edges[1:], strict=True):
        if b <= a:
            continue
        chunk = y[a:b]
        idx.append(a + int(np.argmin(chunk)))
        idx.append(a + int(np.argmax(chunk)))
    return np.unique(np.array(idx))


def _downsample_curve(c: Curve, n_out: int) -> Curve:
    idx = minmax_indices(c.y, n_out)
    return Curve(
        c.label,
        c.x[idx] if c.x is not None else None,
        c.y[idx],
        c.c[idx] if c.c is not None else None,
        c.c_label,
    )


# ---------------------------------------------------------------- helpers


def _values(s: pd.Series) -> np.ndarray:
    """numpy values; timezone-aware datetimes become UTC-naive datetime64."""
    if isinstance(s.dtype, pd.DatetimeTZDtype):
        s = s.dt.tz_convert("UTC").dt.tz_localize(None)
    if pd.api.types.is_datetime64_any_dtype(s):
        return s.to_numpy(dtype="datetime64[ns]")
    if pd.api.types.is_bool_dtype(s):
        return s.to_numpy(dtype=float)
    if pd.api.types.is_numeric_dtype(s):
        return s.to_numpy(dtype=float, na_value=np.nan)
    return s.to_numpy(dtype=object)


def _tz_name(s: pd.Series) -> str | None:
    return "UTC" if isinstance(s.dtype, pd.DatetimeTZDtype) else None


def _is_datetime(a: np.ndarray) -> bool:
    return np.issubdtype(a.dtype, np.datetime64)


def _is_numeric(a: np.ndarray) -> bool:
    return np.issubdtype(a.dtype, np.number)


def _as_float(a: np.ndarray | None) -> np.ndarray:
    if a is None:
        raise ValueError("no values")
    if _is_datetime(a):
        return mdates.date2num(a)
    return a.astype(float)


def _color_norm(curves: list[Curve]):
    from matplotlib.colors import Normalize

    allc = np.concatenate([c.c for c in curves if c.c is not None])
    return Normalize(vmin=float(np.nanmin(allc)), vmax=float(np.nanmax(allc)))


def is_plottable(s: pd.Series) -> bool:
    """Numeric or datetime: usable as X or Y without further conversion."""
    return bool(pd.api.types.is_numeric_dtype(s) or pd.api.types.is_datetime64_any_dtype(s))
