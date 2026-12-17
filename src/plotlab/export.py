"""Export the plot (PNG, PDF, SVG), the plotted data (CSV) and the fit report (no Qt)."""

from __future__ import annotations

import csv
import io
import math
import re
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd
from matplotlib.figure import Figure

from plotlab.formula import FormulaError
from plotlab.plotting import NO_X_TYPES, XYZ_TYPES

if TYPE_CHECKING:
    from plotlab.gui.controller import PlotController

CM_PER_INCH = 2.54
FIGURE_FORMATS = ("png", "pdf", "svg")


class ExportError(Exception):
    """An export that cannot be done. The message is meant for the user."""


# ---------------------------------------------------------------- figure


@dataclass
class FigureOptions:
    width: float = 16.0
    height: float = 10.0
    unit: str = "cm"  # "cm" or "in"
    dpi: int = 300
    transparent: bool = False

    def inches(self) -> tuple[float, float]:
        f = 1 / CM_PER_INCH if self.unit == "cm" else 1.0
        return self.width * f, self.height * f

    def pixels(self) -> tuple[int, int]:
        """Size of a PNG: inches x dpi, rounded to whole pixels."""
        w, h = self.inches()
        return round(w * self.dpi), round(h * self.dpi)

    def check(self) -> None:
        if self.unit not in ("cm", "in"):
            raise ExportError(f"Unknown unit {self.unit!r}; use cm or in.")
        if not (0 < self.width <= 200 and 0 < self.height <= 200):
            raise ExportError("Width and height must be above 0 and at most 200.")
        if not 10 <= self.dpi <= 2400:
            raise ExportError("DPI must be between 10 and 2400.")
        w, h = self.pixels()
        if w * h > 25e7:
            raise ExportError(f"{w} x {h} pixels is too large; lower the size or the DPI.")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> FigureOptions:
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in known})


def export_figure_object(
    ctl: PlotController,
    options: FigureOptions,
    view: list[tuple[tuple[float, float], tuple[float, float]]] | None = None,
) -> Figure:
    """The plot drawn on a new figure of the export size, with the window's view."""
    if ctl.loaded is None:
        raise ExportError("There is no plot to export; open a file first.")
    w_px, h_px = options.pixels()
    # whole pixels, so the PNG has exactly the size asked for
    fig = Figure(figsize=(w_px / options.dpi, h_px / options.dpi), layout="constrained")
    ctl.render(fig)
    if view and len(view) == len(fig.axes):
        for ax, (xlim, ylim) in zip(fig.axes, view, strict=True):
            ax.set_xlim(xlim)
            ax.set_ylim(ylim)
    return fig


def export_figure(
    ctl: PlotController,
    path: str | Path,
    options: FigureOptions | None = None,
    view: list[tuple[tuple[float, float], tuple[float, float]]] | None = None,
) -> Path:
    """Draw the plot again at the requested size and save it; the format comes from
    the file ending (.png, .pdf, .svg). ``view`` gives the (xlim, ylim) of each axes of
    the window's figure, so a zoomed view is exported as shown."""
    options = options or FigureOptions()
    options.check()
    path = Path(path)
    fmt = path.suffix.lower().lstrip(".")
    if fmt not in FIGURE_FORMATS:
        raise ExportError(f"Unknown figure format {path.suffix!r}; use .png, .pdf or .svg.")
    fig = export_figure_object(ctl, options, view)
    fig.savefig(
        path,
        format=fmt,
        dpi=options.dpi,
        transparent=options.transparent,
        facecolor="none" if options.transparent else "white",
    )
    return path


# ---------------------------------------------------------------- data


DATASET_MODES = {
    "each": "one file per dataset (into a folder)",
    "long": "one file, long form (dataset, x, y, ...)",
    "active": "the active dataset only",
}


@dataclass
class CsvOptions:
    delimiter: str = ","
    decimal: str = "."
    comment_header: bool = True
    formula_grid: bool = False  # also write the formula on a dense X grid (second file)
    # with several visible datasets: "each" (one file per dataset, into a folder),
    # "long" (one file, a row per dataset, row and Y column) or "active" (as one file)
    datasets: str = "each"

    def check(self) -> None:
        if self.delimiter not in (",", ";", "\t", " "):
            raise ExportError("The delimiter must be comma, semicolon, tab or space.")
        if self.decimal not in (".", ","):
            raise ExportError("The decimal separator must be '.' or ','.")
        if self.delimiter == self.decimal:
            raise ExportError("The delimiter and the decimal separator must differ.")
        if self.datasets not in DATASET_MODES:
            raise ExportError(f"Unknown choice for several datasets: {self.datasets!r}.")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> CsvOptions:
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in known})


def plotted_data(ctl: PlotController) -> pd.DataFrame:
    """The columns of the current plot, every row (display thinning is not applied).

    X, the Y columns, color/Z and error columns, formula columns, the formula curve
    (evaluated on every row) and the fit curve (NaN outside the fit range). Column
    names carry units where known.
    """
    if ctl.loaded is None:
        raise ExportError("There is no data to export; open a file first.")
    df = ctl.loaded.data
    spec = ctl.effective_spec()
    out: dict[str, Any] = {}

    def add(name: str, values) -> None:
        key, k = name, 2
        while key in out:
            key, k = f"{name} ({k})", k + 1
        out[key] = values

    if spec.plot_type not in NO_X_TYPES:
        if spec.x is None:
            add("Row", np.arange(1, len(df) + 1))
        else:
            add(ctl.label(spec.x), _plain(df[spec.x]))
    ys = spec.ys[:1] if spec.plot_type in XYZ_TYPES or spec.plot_type in NO_X_TYPES else spec.ys
    for col in (*ys, spec.z, spec.color_by, spec.xerr, spec.yerr):
        if col is not None and ctl.label(col) not in out:
            add(ctl.label(col), _plain(df[col]))
    for c in ctl.formula.columns_made:
        if c.name in df.columns and ctl.label(c.name) not in out:
            add(ctl.label(c.name), _plain(df[c.name]))
    fc = ctl.formula
    if fc.show_curve and fc.parsed is not None:
        try:
            add(f"Formula: {fc.text}", fc.evaluate_rows())
        except FormulaError:
            pass
    r = ctl.fit.current_result()
    if r is not None and ctl.fit.show_fit:
        add(f"Fit: {ctl.label(ctl.fit.target)}", r.y_fit)
        if ctl.fit.show_residuals:
            add("Fit residual", r.residuals)
    return pd.DataFrame(out)


def formula_grid_data(ctl: PlotController) -> pd.DataFrame:
    """The formula on its dense X grid (``grid_points`` values over the X range)."""
    fc = ctl.formula
    if ctl.loaded is None or fc.parsed is None:
        raise ExportError("There is no formula to export on a grid; type one first.")
    try:
        grid, values = fc.grid_values()
    except FormulaError as e:
        raise ExportError(f"The formula cannot be written on a grid: {e}") from None
    x = ctl.spec.x
    column = ctl.loaded.data[x]
    if isinstance(column.dtype, pd.DatetimeTZDtype):
        grid = pd.Series(grid).dt.tz_localize("UTC")
    return pd.DataFrame({ctl.label(x): grid, f"Formula: {fc.text}": values})


def grid_path(path: str | Path) -> Path:
    """Name of the second file: ``data.csv`` -> ``data_formula_grid.csv``."""
    path = Path(path)
    return path.with_name(f"{path.stem}_formula_grid{path.suffix}")


def export_csv(
    ctl: PlotController, path: str | Path, options: CsvOptions | None = None
) -> list[Path]:
    """Write the plotted data; with ``formula_grid`` also the formula on a dense grid
    (:func:`grid_path`). Returns the files written."""
    options = options or CsvOptions()
    options.check()
    tables = [(Path(path), plotted_data(ctl), _comment_lines(ctl))]
    if options.formula_grid:
        lines = [*_comment_lines(ctl)[:1], f"Formula ({ctl.formula.mode}): {ctl.formula.text}"]
        lines.append(f"on {ctl.formula.grid_points} evenly spaced X values")
        lines.append(_params(ctl.formula.param_values()))
        tables.append((grid_path(path), formula_grid_data(ctl), lines))
    return _write_tables(tables, options)  # everything was computed before writing


def _plain(s: pd.Series):
    """Zoned times are written in UTC with the zone (+00:00), so the file is unambiguous."""
    if isinstance(s.dtype, pd.DatetimeTZDtype):
        return s.dt.tz_convert("UTC")
    return s.to_numpy()


def _comment_lines(ctl: PlotController) -> list[str]:
    lines = [f"PlotLab export of {ctl.path}"]
    fc = ctl.formula
    if fc.text.strip() and fc.show_curve:
        lines.append(f"Formula ({fc.mode}): {fc.text}")
    for c in fc.columns_made:
        lines.append(f"Column {c.name!r} = {c.text}  with {_params(c.params)}")
    r = ctl.fit.current_result()
    if r is not None and ctl.fit.show_fit:
        lines.append(
            f"Fit of {ctl.fit.target}: {fc.text}; R2 = {r.r_squared:.6g}, RMSE = {r.rmse:.6g}"
        )
    return lines


def _params(params: dict[str, float]) -> str:
    return ", ".join(f"{k} = {v:.8g}" for k, v in params.items()) or "no parameters"


# ---------------------------------------------------------------- fit report


def fit_report_rows(ctl: PlotController) -> list[list[str]]:
    """The fit report as rows: parameters, then statistics, then the setup."""
    ft = ctl.fit
    r = ft.current_result()
    if r is None:
        raise ExportError("There is no fit result for this formula; press Fit first.")
    rows = [["parameter", "value", "standard error", "fitted"]]
    for name, value in r.values.items():
        err = r.stderr.get(name)
        rows.append(
            [
                name,
                f"{value:.10g}",
                "" if err is None or not math.isfinite(err) else f"{err:.6g}",
                "yes" if name in r.fitted else "no (fixed)",
            ]
        )
    lo, hi = ft.range_text()
    by = "rows" if ft.range_by == "rows" else "X"
    rows += [
        [],
        ["R2", f"{r.r_squared:.10g}"],
        ["RMSE", f"{r.rmse:.10g}"],
        ["points", str(r.n_points)],
        [f"range ({by})", lo or "start", hi or "end"],
        [],
        ["formula", ctl.formula.text],
        ["fitted column", str(ft.target)],
        ["X column", str(ctl.spec.x or "row number")],
        ["data file", str(ctl.path)],
    ]
    for name, (b_lo, b_hi) in sorted(ft.bounds.items()):
        if name in r.fitted and (math.isfinite(b_lo) or math.isfinite(b_hi)):
            rows.append([f"bounds of {name}", f"{b_lo:g}", f"{b_hi:g}"])
    rows += [["note", w] for w in r.warnings]
    return rows


def export_fit_report(ctl: PlotController, path: str | Path) -> Path:
    """``.csv``: comma-separated rows; anything else: aligned plain text.

    With several datasets in the plot, one section per dataset that has a fit.
    """
    path = Path(path)
    datasets = getattr(ctl, "loaded_datasets", [ctl])
    if len(datasets) <= 1:
        sections = [(None, fit_report_rows(ctl))]
    else:
        sections = [
            (ds.label_text, fit_report_rows(ds))
            for ds in datasets
            if ds.fit.current_result() is not None
        ]
        if not sections:
            raise ExportError("No dataset has a fit result; press Fit first.")
    if path.suffix.lower() == ".csv":
        rows: list[list[str]] = []
        for name, part in sections:
            if name is not None:
                if rows:
                    rows.append([])
                rows.append(["dataset", name])
            rows += part
        buf = io.StringIO()
        csv.writer(buf, lineterminator="\n").writerows(rows)
        path.write_text(buf.getvalue(), encoding="utf-8")
        return path
    lines = ["PlotLab fit report", ""]
    for name, rows in sections:
        if name is not None:
            lines += [f"== Dataset: {name} ==", ""]
        width = max(len(r[0]) for r in rows if r)
        for r in rows:
            lines.append("" if not r else f"{r[0]:<{width}}  " + "  ".join(r[1:]))
        lines.append("")
    path.write_text("\n".join(lines).rstrip("\n") + "\n", encoding="utf-8")
    return path


# ---------------------------------------------------------------- several datasets


def long_form_data(ctl: PlotController) -> pd.DataFrame:
    """All visible datasets in one table, one row per dataset, data row and Y column.

    Columns: dataset, x column, x, y column, y, x error, y error, formula (the
    dataset's formula curve on that row, if shown), fit (the dataset's fit curve, on
    the rows of the fitted Y column). Formula columns count as Y columns.
    """
    parts = []
    for ds in ctl.visible_datasets():
        df = ds.loaded.data
        spec = ds.effective_spec()
        n = len(df)
        if spec.plot_type in NO_X_TYPES:
            x_name, x = "", np.full(n, np.nan)
        elif spec.x is None:
            x_name, x = "Row", np.arange(1, n + 1)
        else:
            x_name, x = ds.label(spec.x), _plain(df[spec.x])
        ys = list(spec.ys[:1] if spec.plot_type in XYZ_TYPES | NO_X_TYPES else spec.ys)
        ys += [c.name for c in ds.formula.columns_made if c.name in df and c.name not in ys]
        formula = None
        fc = ds.formula
        if fc.show_curve and fc.parsed is not None:
            try:
                formula = fc.evaluate_rows()
            except FormulaError:
                formula = None
        r = ds.fit.current_result()
        fit_on = r is not None and ds.fit.show_fit
        for y in ys:
            part = pd.DataFrame(
                {
                    "dataset": ds.label_text,
                    "x column": x_name,
                    "x": x,
                    "y column": ds.label(y),
                    "y": _plain(df[y]),
                    "x error": _plain(df[spec.xerr]) if spec.xerr else np.nan,
                    "y error": _plain(df[spec.yerr]) if spec.yerr else np.nan,
                    "formula": formula if formula is not None else np.nan,
                    "fit": r.y_fit if fit_on and ds.fit.target == y else np.nan,
                }
            )
            parts.append(part)
    if not parts:
        raise ExportError("No visible dataset to export.")
    table = pd.concat(parts, ignore_index=True)
    for col in ("x error", "y error", "formula", "fit"):
        if table[col].isna().all():
            del table[col]
    return table


def safe_file_name(name: str) -> str:
    """A file name made from a dataset label: no folders, no odd characters."""
    stem = name.rsplit(".", 1)[0] if "." in name else name
    stem = re.sub(r"[^\w\-. ]+", "_", stem).strip(" ._") or "dataset"
    return stem[:100]


def export_data(ctl: PlotController, target: str | Path, options: CsvOptions | None = None):
    """Export the plotted data, as the options say. ``target`` is a file, or a folder
    for one file per dataset. Returns the files written."""
    options = options or CsvOptions()
    options.check()
    shown = ctl.visible_datasets()
    if len(shown) <= 1 or options.datasets == "active":
        source = shown[0] if len(shown) == 1 and options.datasets != "active" else ctl.active
        target = Path(target)
        if target.is_dir():  # a folder (one file per dataset) with one dataset in it
            target = target / f"{safe_file_name(source.label_text)}.csv"
        return export_csv(source, target, options)
    if options.datasets == "long":
        return _write_tables([(Path(target), long_form_data(ctl), _long_comments(ctl))], options)
    folder = Path(target)
    if not folder.is_dir():
        raise ExportError(f"{folder} is not a folder.")
    written: list[Path] = []
    used: set[str] = set()
    plans = []
    for ds in shown:
        stem, k = safe_file_name(ds.label_text), 2
        name = f"{stem}.csv"
        while name.lower() in used:
            name, k = f"{stem} ({k}).csv", k + 1
        used.add(name.lower())
        plans.append((ds, folder / name))
    for ds, _path in plans:  # check each before writing any
        plotted_data(ds)
        if options.formula_grid and ds.formula.parsed is not None:
            formula_grid_data(ds)
    for ds, path in plans:
        grid = options.formula_grid and ds.formula.parsed is not None
        written += export_csv(ds, path, replace(options, formula_grid=grid))
    return written


def _long_comments(ctl: PlotController) -> list[str]:
    lines = ["PlotLab export of several datasets (long form)"]
    for ds in ctl.visible_datasets():
        lines.append(f"Dataset {ds.label_text!r}: {ds.path}")
        fc = ds.formula
        if fc.text.strip() and fc.show_curve:
            lines.append(f"  formula ({fc.mode}): {fc.text}")
    return lines


def _write_tables(tables, options: CsvOptions) -> list[Path]:
    for out, table, comments in tables:
        buf = io.StringIO()
        if options.comment_header:
            for line in comments:
                buf.write(f"# {line}\n")
        table.to_csv(
            buf,
            sep=options.delimiter,
            decimal=options.decimal,
            index=False,
            quoting=csv.QUOTE_MINIMAL,
        )
        out.write_text(buf.getvalue(), encoding="utf-8")
    return [t[0] for t in tables]
