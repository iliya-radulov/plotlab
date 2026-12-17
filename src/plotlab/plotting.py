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

from collections.abc import Callable, Sequence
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
MAPPING_FIELDS = ("x", "ys", "color_by", "z", "xerr", "yerr")
LEGEND_LOCATIONS = (
    "best",
    "upper right",
    "upper left",
    "lower left",
    "lower right",
    "center left",
    "center right",
    "lower center",
    "upper center",
    "center",
)


@dataclass(frozen=True)
class PlotSpec:
    """Everything needed to draw one plot from one table."""

    plot_type: str = "line"
    x: str | None = None
    ys: tuple[str, ...] = ()
    color_by: str | None = None
    z: str | None = None  # heatmap / contour value column
    xerr: str | None = None  # error bar columns (half-widths, same unit as X / Y)
    yerr: str | None = None
    levels: int = 10  # contour levels
    title: str = ""
    xlabel: str = ""  # "" -> column name with unit
    ylabel: str = ""  # "" -> the Y column (with unit) if there is one, else blank
    xlog: bool = False
    ylog: bool = False
    xlim: tuple[float | None, float | None] = (None, None)
    ylim: tuple[float | None, float | None] = (None, None)
    grid: bool = True
    legend: bool = True
    legend_loc: str = "best"  # one of LEGEND_LOCATIONS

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
    c: np.ndarray | None = None  # values of the color-by column (Z for heatmap/contour)
    c_label: str = ""  # its label (with unit), for the colorbar
    xerr: np.ndarray | None = None
    yerr: np.ndarray | None = None
    # look (None: matplotlib's default for the plot type)
    color: str | None = None
    linestyle: str | None = None
    marker: str | None = None
    alpha: float | None = None


@dataclass
class Layer:
    """One dataset to draw: its table, its column mapping and how it looks."""

    df: pd.DataFrame
    spec: PlotSpec  # the plot's settings with this dataset's columns
    label: Callable[[str], str] = str  # column -> label with unit
    name: str = ""  # legend name of the dataset (used when there are several)
    color: str | None = None
    linestyle: str | None = None
    marker: str | None = None
    right: bool = False  # on the right-hand Y axis
    overlays: Sequence[Overlay] = ()
    residuals: Overlay | None = None


@dataclass
class Overlay:
    """An extra curve on top of the data (a formula or a fit), in data coordinates."""

    x: np.ndarray
    y: np.ndarray
    label: str
    linestyle: str = "--"
    marker: str = ""
    color: str | None = None  # None: the colour of the dataset it belongs to
    linewidth: float = 1.6


@dataclass
class RenderResult:
    n_points: int = 0  # points in the selected data
    n_shown: int = 0  # points actually drawn
    warnings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # neutral facts, e.g. the grid type

    @property
    def downsampled(self) -> bool:
        return self.n_shown < self.n_points

    def status(self) -> str:
        if self.downsampled:
            return (
                f"Showing {self.n_shown:,} of {self.n_points:,} points "
                "(min/max envelope, display only; the data is not changed)."
            )
        return " ".join([f"{self.n_points:,} points.", *self.notes])


# ---------------------------------------------------------------- plot types


class Note(str):
    """A message from a plot function that is information, not a warning."""


def _colorable(spec: PlotSpec, curves: list[Curve]) -> bool:
    return spec.color_by is not None and any(c.c is not None for c in curves)


def plot_line(ax: Axes, curves: list[Curve], spec: PlotSpec) -> list[str]:
    if not _colorable(spec, curves):
        for c in curves:
            (ln,) = ax.plot(c.x, c.y, label=c.label, **_line_style(c))
            _errorbars(ax, c, ln.get_color())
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
        _errorbars(ax, c, "0.5")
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
            if c.linestyle:
                ln.set_linestyle(c.linestyle)
            if not colored:
                ln.set_marker(c.marker or "o")
                ln.set_markersize(3)
                if c.color:
                    ln.set_color(c.color)
                _errorbars(ax, c, ln.get_color())
                continue
            ln.set_color("0.6")
        if colored:
            sc = ax.scatter(c.x, c.y, c=c.c, s=9, cmap="viridis", norm=norm, label=c.label)
            _errorbars(ax, c, "0.5")
        else:
            style = {"color": c.color} if c.color else {}
            pc = ax.scatter(c.x, c.y, s=9, label=c.label, marker=c.marker or "o", **style)
            _errorbars(ax, c, pc.get_facecolor()[0])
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
    ax.hist(values, bins="auto", label=c.label, color=c.color, alpha=c.alpha)
    if len(curves) > 1:
        warnings.append(f"Histogram shows one column: {c.label}. The other Y columns are ignored.")
    if spec.color_by:
        warnings.append("Color by is not used for histograms.")
    if spec.xerr or spec.yerr:
        warnings.append("Error bars are not used for histograms.")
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
        ax.bar(
            base + (i - (n - 1) / 2) * width,
            c.y,
            width=width,
            yerr=c.yerr,
            capsize=2 if c.yerr is not None else 0,
            label=c.label,
            color=c.color,
            alpha=c.alpha,
        )
    if len(base) > 2000:
        warnings.append(f"{len(base):,} bars: a bar chart of this size is slow and hard to read.")
    if spec.color_by:
        warnings.append("Color by is not used for bar charts.")
    if spec.xerr:
        warnings.append("X error bars are not used for bar charts.")
    return warnings


def _line_style(c: Curve) -> dict:
    style = {}
    if c.color:
        style["color"] = c.color
    if c.linestyle:
        style["linestyle"] = c.linestyle
    if c.marker:
        style.update(marker=c.marker, markersize=3)
    return style


def _errorbars(ax: Axes, c: Curve, color) -> None:
    if c.xerr is None and c.yerr is None:
        return
    ax.errorbar(
        c.x,
        c.y,
        xerr=c.xerr,
        yerr=c.yerr,
        fmt="none",
        ecolor=color,
        elinewidth=0.8,
        capsize=2,
    )


# ---------------------------------------------------------------- X, Y, Z plots

# Up to this many (x, y) points, scattered data is triangulated without a warning.
MAX_TRIANGULATED = 200_000


@dataclass
class Grid:
    """Z on a regular grid (``z[i, j]`` at ``y[i]``, ``x[j]``), or None if scattered."""

    x: np.ndarray
    y: np.ndarray
    z: np.ndarray  # 2-D, NaN where there is no value
    duplicates: bool = False  # some (x, y) pairs had several values (averaged)


def regular_grid(x: np.ndarray, y: np.ndarray, z: np.ndarray) -> Grid | None:
    """Arrange the points on a grid if they lie on one, else None.

    The points form a regular grid if their distinct X and Y values (after
    rounding away float noise) span a rectangle that is at least half filled.
    Measured maps usually fill all of it; a scattered set fills almost none.
    """
    xr, yr = _snap(x), _snap(y)
    ux, xi = np.unique(xr, return_inverse=True)
    uy, yi = np.unique(yr, return_inverse=True)
    if len(ux) < 2 or len(uy) < 2:
        return None
    cells = len(ux) * len(uy)
    flat = yi * len(ux) + xi
    filled = np.unique(flat)
    if len(filled) < 0.5 * cells or cells > 25_000_000:
        return None
    sums = np.bincount(flat, weights=z, minlength=cells)
    counts = np.bincount(flat, minlength=cells)
    with np.errstate(invalid="ignore", divide="ignore"):
        grid = np.where(counts > 0, sums / np.maximum(counts, 1), np.nan)
    return Grid(ux, uy, grid.reshape(len(uy), len(ux)), duplicates=bool((counts > 1).any()))


def _snap(a: np.ndarray) -> np.ndarray:
    scale = np.nanmax(np.abs(a)) if len(a) else 0.0
    if not np.isfinite(scale) or scale == 0:
        return a
    return np.round(a / scale, 9) * scale


# A triangle is a gap if its longest edge is this many times the median edge
# (in axis-range units, so X and Y in different units count equally).
GAP_EDGE_FACTOR = 6.0
# If gap triangles cover more than this fraction of the triangulated area, the
# points do not cover an area (e.g. a time series) and are not interpolated.
MAX_GAP_FRACTION = 0.5


def long_triangles(tri) -> np.ndarray:
    """Boolean mask of triangles that bridge gaps where there is no data."""
    x, y = tri.x, tri.y
    sx = np.ptp(x) or 1.0
    sy = np.ptp(y) or 1.0
    pts = np.column_stack([x / sx, y / sy])[tri.triangles]  # (n, 3, 2)
    edges = np.linalg.norm(pts - np.roll(pts, 1, axis=1), axis=2)  # (n, 3)
    longest = edges.max(axis=1)
    median = np.median(edges)
    if median == 0:
        return np.zeros(len(longest), dtype=bool)
    return longest > GAP_EDGE_FACTOR * median


# Neighbours (sorted by X) whose Y differs by less than this share of the Y range,
# in the median, mean the points trace a curve Y(X) rather than cover an area.
CURVE_STEP = 0.02


def follows_a_curve(x: np.ndarray, y: np.ndarray) -> bool:
    """True for a time series or a sweep: Y is (nearly) a smooth function of X."""
    if len(x) < 3:
        return True
    ry = np.ptp(y)
    if ry == 0:
        return True
    order = np.argsort(x, kind="stable")
    step = np.median(np.abs(np.diff(y[order]))) / ry
    return bool(step < CURVE_STEP)


def gap_area_fraction(tri, gaps: np.ndarray) -> float:
    """Share of the triangulated area (in axis-range units) covered by gap triangles."""
    sx = np.ptp(tri.x) or 1.0
    sy = np.ptp(tri.y) or 1.0
    p = np.column_stack([tri.x / sx, tri.y / sy])[tri.triangles]
    a, b, c = p[:, 0], p[:, 1], p[:, 2]
    area = 0.5 * np.abs(
        (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (c[:, 0] - a[:, 0]) * (b[:, 1] - a[:, 1])
    )
    total = area.sum()
    return float(area[gaps].sum() / total) if total > 0 else 1.0


def plot_heatmap(ax: Axes, curves: list[Curve], spec: PlotSpec) -> list[str]:
    return _xyz(ax, curves, spec, contour=False)


def plot_contour(ax: Axes, curves: list[Curve], spec: PlotSpec) -> list[str]:
    return _xyz(ax, curves, spec, contour=True)


def _xyz(ax: Axes, curves: list[Curve], spec: PlotSpec, contour: bool) -> list[str]:
    from matplotlib.tri import Triangulation

    warnings: list[str] = []
    c = curves[0]
    x, y, z = _as_float(c.x), c.y, c.c
    levels = max(2, int(spec.levels))
    grid = regular_grid(x, y, z)
    if grid is not None:
        zm = np.ma.masked_invalid(grid.z)
        if contour:
            m = ax.contourf(grid.x, grid.y, zm, levels=levels, cmap="viridis")
            ax.contour(grid.x, grid.y, zm, levels=m.levels, colors="k", linewidths=0.5)
        else:
            m = ax.pcolormesh(grid.x, grid.y, zm, shading="nearest", cmap="viridis")
        note = f"Regular grid {len(grid.x)} × {len(grid.y)}"
        missing = int(np.isnan(grid.z).sum())
        if missing:
            note += f", {missing} empty cell(s)"
        if grid.duplicates:
            note += ", repeated points averaged"
        warnings_note = note + "."
    else:
        if len(x) > MAX_TRIANGULATED:
            warnings.append(f"{len(x):,} scattered points: triangulating them is slow.")
        why = None
        tri = gaps = None
        if follows_a_curve(x, y):
            why = "path"
        else:
            try:
                tri = Triangulation(x, y)
                gaps = long_triangles(tri)
            except (ValueError, RuntimeError) as e:
                why = f"Could not triangulate the points (are they all on a line?): {e}"
            else:
                if gap_area_fraction(tri, gaps) > MAX_GAP_FRACTION:
                    why = "path"
        if why is not None:
            # The points follow a path (e.g. a time series), they do not cover an area:
            # interpolating between them would invent values. Show the points themselves.
            m = ax.scatter(x, y, c=z, s=9, cmap="viridis")
            if why == "path":
                why = (
                    f"These points lie along a path, not over an area, so a {spec.plot_type} "
                    "would fill large gaps with invented values."
                )
            warnings.append(why + " They are shown as points colored by Z instead.")
            warnings_note = f"Scattered points ({len(x):,}), not an area."
        else:
            tri.set_mask(gaps)
            if contour:
                m = ax.tricontourf(tri, z, levels=levels, cmap="viridis")
                ax.tricontour(tri, z, levels=m.levels, colors="k", linewidths=0.5)
            else:
                m = ax.tripcolor(tri, z, shading="gouraud", cmap="viridis")
            warnings_note = f"Scattered points ({len(x):,}), triangulated."
            if gaps.any():
                warnings_note += f" {int(gaps.sum())} triangle(s) across gaps left empty."
    if c.x is not None and _is_datetime(c.x):
        ax.xaxis_date()
    _colorbar(ax, m, curves)
    if spec.color_by:
        warnings.append(f"Color by is not used for {spec.plot_type}; Z gives the colors.")
    if spec.xerr or spec.yerr:
        warnings.append(f"Error bars are not used for {spec.plot_type}.")
    warnings.append(Note(warnings_note))
    return warnings


# A plot function returns messages: warnings, or Note(...) for neutral information.
PlotFunc = Callable[[Axes, list[Curve], PlotSpec], list[str]]

# name shown in the GUI -> function. Order = order in the plot-type list.
PLOT_TYPES: dict[str, PlotFunc] = {
    "line": plot_line,
    "scatter": plot_scatter,
    "line+markers": plot_line_markers,
    "histogram": plot_histogram,
    "bar": plot_bar,
    "heatmap": plot_heatmap,
    "contour": plot_contour,
}

# Types that are thinned when they have too many points.
DOWNSAMPLED_TYPES = {"line", "scatter", "line+markers"}
# Types that do not use the X column.
NO_X_TYPES = {"histogram"}
# Types that take X, the first Y and a Z column.
XYZ_TYPES = {"heatmap", "contour"}
# Types that can show formula / fit curves on top.
OVERLAY_TYPES = {"line", "scatter", "line+markers", "bar"}
# Types that draw error bars (bar: Y only).
ERRORBAR_TYPES = {"line", "scatter", "line+markers", "bar"}


# ---------------------------------------------------------------- render


def render(
    fig: Figure,
    df: pd.DataFrame,
    spec: PlotSpec,
    label: Callable[[str], str] = str,
    max_points: int = MAX_DISPLAY_POINTS,
    overlays: Sequence[Overlay] = (),
    residuals: Overlay | None = None,
) -> RenderResult:
    """Clear ``fig`` and draw ``spec``. ``label(col)`` gives axis labels with units.

    ``overlays`` are extra curves (formulas, fits) drawn on top with the same X;
    ``residuals`` (of a fit) go into a small panel under the plot.
    """
    layer = Layer(df, spec, label, overlays=overlays, residuals=residuals)
    return render_layers(fig, [layer], spec, max_points)


# Several Y columns of one dataset (in a plot of several datasets) differ by these.
_Y_LINESTYLES = ("-", "--", ":", "-.")
_Y_MARKERS = ("o", "s", "^", "D", "v")


def render_layers(
    fig: Figure,
    layers: Sequence[Layer],
    spec: PlotSpec,
    max_points: int = MAX_DISPLAY_POINTS,
) -> RenderResult:
    """Clear ``fig`` and draw one or more datasets on shared axes.

    ``spec`` holds the settings of the whole plot (type, labels, limits, log, grid,
    legend); each layer's own ``spec`` gives its columns. Layers with ``right`` go
    on a second Y axis. With one layer the result is the same as :func:`render`.
    """
    fig.clear()
    rax = None
    residuals = next((ly.residuals for ly in layers if ly.residuals is not None), None)
    if residuals is not None and spec.plot_type in OVERLAY_TYPES:
        gs = fig.add_gridspec(2, 1, height_ratios=[3, 1])
        ax = fig.add_subplot(gs[0])
        rax = fig.add_subplot(gs[1], sharex=ax)
    else:
        ax = fig.add_subplot(111)
    result = RenderResult()
    if spec.plot_type not in PLOT_TYPES:
        raise ValueError(f"Unknown plot type {spec.plot_type!r}.")
    multi = len(layers) > 1

    def stop(text: str, warning: str | None = None) -> RenderResult:
        if rax is not None:
            rax.remove()
        ax.text(0.5, 0.5, text, ha="center", va="center")
        ax.set_axis_off()
        if warning:
            result.warnings.append(warning)
        return result

    # layer, its spec as drawn, curves, (auto X label, auto Y label)
    drawn: list[tuple[Layer, PlotSpec, list[Curve], tuple[str, str]]] = []
    for ly in layers:
        s = ly.spec
        where = f"{ly.name}: " if multi else ""
        used = (s.x, s.color_by, s.z, s.xerr, s.yerr, *s.ys)
        missing = [c for c in used if c and c not in ly.df.columns]
        if missing:
            raise ValueError(f"{where}Column(s) not in the data: {', '.join(missing)}.")
        if not s.ys:
            if not multi:
                return stop("Choose at least one Y column", "No Y column selected.")
            result.warnings.append(f"{where}no Y column selected.")
            continue
        if spec.plot_type in XYZ_TYPES and not s.z:
            return stop(
                "Choose a Z column", f"{where}{spec.plot_type.capitalize()} needs a Z column."
            )
        if multi and s.color_by:
            result.warnings.append(
                f"{where}Color by is used only when one dataset is shown; "
                "the datasets have their own colours."
            )
            s = s.with_changes(color_by=None)
        uses_x = spec.plot_type not in NO_X_TYPES and s.x is not None
        curves, skipped = _make_curves(ly.df, s, ly.label, uses_x)
        result.warnings += [where + w for w in skipped]
        if not curves:
            continue
        autos = _auto_labels(ly, s, curves, uses_x, spec)
        for j, c in enumerate(curves):
            if multi:
                c.label = ly.name if len(curves) == 1 else f"{ly.name}: {c.label}"
                if spec.plot_type in ("histogram", "bar"):
                    c.alpha = 0.6
            c.color = ly.color
            c.linestyle = ly.linestyle
            c.marker = ly.marker
            if multi and j > 0:  # several Y of one dataset: same colour, other line/marker
                if spec.plot_type == "scatter":
                    c.marker = _Y_MARKERS[j % len(_Y_MARKERS)]
                else:
                    c.linestyle = _Y_LINESTYLES[j % len(_Y_LINESTYLES)]
        drawn.append((ly, s, curves, autos))
    if not drawn:
        return stop("Nothing to plot")

    all_curves = [c for _, _, cs, _ in drawn for c in cs]
    result.n_points = sum(len(c.y) for c in all_curves)
    if spec.plot_type in DOWNSAMPLED_TYPES and result.n_points > max_points:
        per_curve = max(2, max_points // len(all_curves))
        drawn = [
            (ly, s, [_downsample_curve(c, per_curve) for c in cs], a) for ly, s, cs, a in drawn
        ]
    result.n_shown = sum(len(c.y) for _, _, cs, _ in drawn for c in cs)
    if spec.plot_type == "histogram":
        result.n_points = result.n_shown = sum(len(cs[0].y) for _, _, cs, _ in drawn)

    ax2 = ax.twinx() if any(ly.right for ly, _, _, _ in drawn) else None
    for ly, s, cs, _ in drawn:
        target = ax2 if ly.right else ax
        for msg in PLOT_TYPES[spec.plot_type](target, cs, s):
            msg_text = (f"{ly.name}: " if multi else "") + str(msg)
            if isinstance(msg, Note):
                if msg_text not in result.notes:
                    result.notes.append(msg_text)
            elif msg_text not in result.warnings:
                result.warnings.append(msg_text)
        _draw_overlays(target, spec, ly.overlays, max_points, result)

    # axis labels: typed ones win; else the datasets' own, if they agree
    def agreed(values: list[str], axis: str) -> str:
        if len(set(values)) > 1:
            result.notes.append(
                f"{axis} label: the datasets use different columns or units "
                f"({', '.join(dict.fromkeys(values))}); the first dataset's label is used."
            )
        return values[0] if values else ""

    auto_x = agreed([a[0] for _, _, _, a in drawn], "X")
    left = [a[1] for ly, _, _, a in drawn if not ly.right]
    right = [a[1] for ly, _, _, a in drawn if ly.right]
    auto_y = agreed(left, "Y") if left else ""
    left_curves = [c for ly, _, cs, _ in drawn if not ly.right for c in cs]
    right_curves = [c for ly, _, cs, _ in drawn if ly.right for c in cs]
    _apply_axes(ax, spec, left_curves or right_curves, auto_x, auto_y, result)
    if ax2 is not None:
        ax2.set_ylabel(agreed(right, "Right Y"))
        _apply_y_scale(ax2, spec, right_curves, result, "right y")
        _plain_numbers(ax2.yaxis)
    if spec.legend:
        handles, labels = ax.get_legend_handles_labels()
        if ax2 is not None:
            h2, l2 = ax2.get_legend_handles_labels()
            handles, labels = handles + h2, labels + l2
        if handles:
            loc = spec.legend_loc if spec.legend_loc in LEGEND_LOCATIONS else "best"
            (ax2 or ax).legend(handles, labels, loc=loc)
    if rax is not None:
        _draw_residuals(ax, rax, residuals, spec)
    return result


def _auto_labels(
    ly: Layer, s: PlotSpec, curves: list[Curve], uses_x: bool, spec: PlotSpec
) -> tuple[str, str]:
    """X and Y label of one dataset, as a plot of that dataset alone would have
    (before the curves are renamed after the dataset)."""
    if spec.plot_type == "histogram":
        return curves[0].label, "Count"
    auto_x = ly.label(s.x) if uses_x and s.x else "Row"
    if uses_x and s.x and _tz_name(ly.df[s.x]):
        auto_x += f" [{_tz_name(ly.df[s.x])}]"
    single = len(curves) == 1 or spec.plot_type in XYZ_TYPES
    return auto_x, curves[0].label if single else ""


def _draw_residuals(ax: Axes, rax: Axes, res: Overlay, spec: PlotSpec) -> None:
    color = res.color or "C0"
    rax.plot(np.asarray(res.x), np.asarray(res.y, dtype=float), ".", markersize=3, color=color)
    rax.axhline(0, color="0.3", linewidth=0.8)
    rax.set_ylabel(res.label)
    rax.set_xlabel(ax.get_xlabel())
    ax.set_xlabel("")
    ax.tick_params(labelbottom=False)
    _plain_numbers(rax.yaxis)
    rax.set_axisbelow(True)
    rax.grid(spec.grid)


def _draw_overlays(
    ax: Axes, spec: PlotSpec, overlays: Sequence[Overlay], max_points: int, result: RenderResult
) -> None:
    if not overlays:
        return
    if spec.plot_type not in OVERLAY_TYPES:
        result.warnings.append(
            f"Formula and fit curves are not drawn on a {spec.plot_type} "
            f"(only on {', '.join(sorted(OVERLAY_TYPES))})."
        )
        return
    for ov in overlays:
        x, y = np.asarray(ov.x), np.asarray(ov.y, dtype=float)
        if len(y) > max_points:
            idx = minmax_indices(np.nan_to_num(y), max_points)
            x, y = x[idx], y[idx]
        ax.plot(
            x,
            y,
            linestyle=ov.linestyle,
            marker=ov.marker,
            color=ov.color,
            linewidth=ov.linewidth,
            markersize=3,
            label=ov.label,
            zorder=3,
        )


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
    c_col = spec.z if spec.plot_type in XYZ_TYPES else spec.color_by
    if c_col:
        c_all = _values(df[c_col])
        if not (_is_numeric(c_all) or _is_datetime(c_all)):
            warnings.append(f"{c_col!r} is not numeric; it is not used for colors.")
            c_all = None
        else:
            c_all = _as_float(c_all)
    if spec.plot_type in XYZ_TYPES and c_all is None:
        return [], warnings + ["Z must be a numeric column."]
    errs = {}
    for name, col in (("xerr", spec.xerr), ("yerr", spec.yerr)):
        if not col or spec.plot_type not in ERRORBAR_TYPES:
            continue
        e = _values(df[col])
        if not _is_numeric(e):
            warnings.append(f"Error column {col!r} is not numeric; no error bars.")
            continue
        if name == "xerr" and x_all is not None and _is_datetime(x_all):
            warnings.append("X error bars are not drawn on a date axis.")
            continue
        e = e.astype(float)
        if (e < 0).any():
            warnings.append(f"Error column {col!r} has negative values; their size is used.")
            e = np.abs(e)
        errs[name] = e
    curves = []
    ys = spec.ys[:1] if spec.plot_type in XYZ_TYPES else spec.ys
    for col in ys:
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
        c_label = label(c_col) if c is not None and c_col else ""
        xerr = errs["xerr"][keep] if "xerr" in errs else None
        yerr = errs["yerr"][keep] if "yerr" in errs else None
        curves.append(Curve(label(col), x, y[keep], c, c_label, xerr, yerr))
    if spec.plot_type in XYZ_TYPES and len(spec.ys) > 1:
        warnings.append(
            f"{spec.plot_type.capitalize()} uses the first Y column only: {label(spec.ys[0])}."
        )
    return curves, warnings


def _apply_axes(
    ax: Axes,
    spec: PlotSpec,
    curves: list[Curve],
    auto_x: str,
    auto_y: str,
    result: RenderResult,
) -> None:
    ax.set_xlabel(spec.xlabel or auto_x)
    ax.set_ylabel(spec.ylabel or auto_y)
    if spec.title:
        ax.set_title(spec.title)

    x0 = curves[0].x
    if x0 is not None and _is_datetime(x0) and spec.plot_type != "histogram":
        locator = mdates.AutoDateLocator()
        ax.xaxis.set_major_locator(locator)
        ax.xaxis.set_major_formatter(date_formatter(locator))

    if spec.xlog:
        data = _log_axis_data(curves, "x", spec.plot_type)
        if data is not None and not (data > 0).any():
            result.warnings.append("Log scale on x: no positive values; kept linear.")
        else:
            if data is not None and (data <= 0).any():
                result.warnings.append("Log scale on x: values <= 0 are not shown.")
            ax.set_xscale("log")
    _apply_y_scale(ax, spec, curves, result, "y")

    for axis in (ax.xaxis, ax.yaxis):
        _plain_numbers(axis)

    if any(v is not None for v in spec.xlim):
        ax.set_xlim(*spec.xlim)
    if any(v is not None for v in spec.ylim):
        ax.set_ylim(*spec.ylim)
    ax.set_axisbelow(True)  # grid lines behind the data (and hidden by heatmap cells)
    ax.grid(spec.grid)


def _apply_y_scale(
    ax: Axes, spec: PlotSpec, curves: list[Curve], result: RenderResult, name: str
) -> None:
    if not spec.ylog or not curves:
        return
    data = _log_axis_data(curves, "y", spec.plot_type)
    if data is not None and not (data > 0).any():
        result.warnings.append(f"Log scale on {name}: no positive values; kept linear.")
        return
    if data is not None and (data <= 0).any():
        result.warnings.append(f"Log scale on {name}: values <= 0 are not shown.")
    ax.set_yscale("log")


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
        c.xerr[idx] if c.xerr is not None else None,
        c.yerr[idx] if c.yerr is not None else None,
    )


# ---------------------------------------------------------------- helpers


def date_formatter(locator) -> mdates.ConciseDateFormatter:
    """Concise date labels, but ticks closer than an hour always show the full time.

    Matplotlib's default writes second ticks as ``41``, ``42`` (and ``40.9`` below one
    second), which is ambiguous on short ranges; here they read ``09:00:41`` and
    ``09:00:40.9``, with the date in the offset text at the end of the axis.
    """
    # levels: years, months, days, hours, minutes, seconds (incl. fractions)
    return mdates.ConciseDateFormatter(
        locator,
        formats=["%Y", "%b", "%d", "%H:%M", "%H:%M", "%H:%M:%S.%f"],
        zero_formats=["", "%Y", "%b", "%b-%d", "%H:%M", "%H:%M:%S.%f"],
        offset_formats=["", "%Y", "%Y-%b", "%Y-%b-%d", "%Y-%b-%d", "%Y-%b-%d"],
    )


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
