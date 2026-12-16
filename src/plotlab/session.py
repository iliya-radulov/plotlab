"""Sessions: save and restore what the window shows, as a small JSON file (no Qt).

A session stores *how* to make the plot, never the data:

* the data file (absolute path and path relative to the session file),
* the import options and hidden columns,
* the plot settings (column mapping, plot type, axes),
* the formula (text, mode, edited aliases, parameters) and its curve settings,
* the formula columns as definitions (formula, parameters, aliases, unit),
* the fit settings (fitted parameters, bounds, range) and the last fit result
  (values, standard errors, R², RMSE) for comparison.

Formula columns and the fit are computed again when the session is loaded.

Files are named ``*.plotlab.json`` and carry ``"version": 1``. A file with a newer
version, broken JSON or the wrong content raises :class:`SessionError` with a
message meant for the user.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd

from plotlab.loaders import ImportOptions, LoadError
from plotlab.plotting import MAPPING_FIELDS, PlotSpec

if TYPE_CHECKING:
    from plotlab.gui.controller import PlotController

VERSION = 1
SUFFIX = ".plotlab.json"
APP = "PlotLab"


class SessionError(Exception):
    """A session file that cannot be read. The message is meant for the user."""


# ---------------------------------------------------------------- state -> dict


def session_state(ctl: PlotController, session_path: str | Path | None = None) -> dict:
    """Everything needed to rebuild the current view, as JSON-ready data."""
    data = None
    if ctl.path is not None:
        absolute = Path(ctl.path).resolve()
        relative = None
        if session_path is not None:
            try:
                relative = Path(
                    os.path.relpath(absolute, Path(session_path).resolve().parent)
                ).as_posix()
            except ValueError:  # another drive on Windows
                relative = None
        data = {"path": str(absolute), "relative": relative, "format": ctl.loaded.meta.format}

    fc, ft = ctl.formula, ctl.fit
    return {
        "app": APP,
        "version": VERSION,
        "data": data,
        "import": {
            "options": ctl.options.to_dict() if ctl.options is not None else None,
            "hidden_columns": list(ctl.hidden),
            "show_empty": ctl.show_empty,
        },
        "plot": ctl.spec.to_dict(),
        "formula": {
            "text": fc.text,
            "mode": fc.mode,
            "aliases": dict(fc.alias_edits),  # {column: alias}, only the edited ones
            "parameters": [
                {"name": p.name, "value": p.value, "min": p.lo, "max": p.hi}
                for p in fc.params.values()
            ],
            "curve": {
                "show": fc.show_curve,
                "on_grid": fc.on_grid,
                "grid_points": fc.grid_points,
            },
            "columns": [
                {
                    "name": c.name,
                    "unit": c.unit,
                    "text": c.text,
                    "mode": c.mode,
                    "parameters": dict(c.params),
                    "aliases": dict(c.aliases),
                }
                for c in fc.columns_made
            ],
        },
        "fit": {
            "fixed": sorted(ft.fixed),
            "bounds": {n: [_num(lo), _num(hi)] for n, (lo, hi) in sorted(ft.bounds.items())},
            "range_by": ft.range_by,
            "x_range": [_x_to_json(v) for v in ft.x_range],
            "row_range": list(ft.row_range),
            "show_fit": ft.show_fit,
            "show_residuals": ft.show_residuals,
            "result": _result_to_json(ft),
        },
    }


def fingerprint(ctl: PlotController) -> str:
    """A string that changes whenever the saved state would change (for the * mark)."""
    state = session_state(ctl)
    return json.dumps(state, sort_keys=True, default=str)


def save_session(ctl: PlotController, path: str | Path) -> Path:
    """Write the session; adds ``.plotlab.json`` if the name has no such ending."""
    path = Path(path)
    if not path.name.endswith(SUFFIX):
        path = path.with_name(path.name.removesuffix(".json") + SUFFIX)
    state = session_state(ctl, path)
    state["saved"] = datetime.now().astimezone().isoformat(timespec="seconds")
    text = json.dumps(state, indent=2, ensure_ascii=False, allow_nan=False)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text + "\n", encoding="utf-8")
    tmp.replace(path)  # never leave a half-written session behind
    return path


# ---------------------------------------------------------------- reading


def read_session(path: str | Path) -> dict:
    """Read and check a session file. Raises SessionError."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise SessionError(f"The session file {path} does not exist.") from None
    except (OSError, UnicodeDecodeError) as e:
        raise SessionError(f"Cannot read {path.name}: {e}") from None
    try:
        state = json.loads(text)
    except json.JSONDecodeError as e:
        raise SessionError(
            f"{path.name} is not a valid session file (broken JSON at line {e.lineno}, "
            f"column {e.colno}: {e.msg})."
        ) from None
    if not isinstance(state, dict) or state.get("app") != APP or "version" not in state:
        raise SessionError(f"{path.name} is not a PlotLab session file.")
    version = state["version"]
    if not isinstance(version, int) or isinstance(version, bool):
        raise SessionError(f"{path.name}: the version {version!r} is not a number.")
    if version > VERSION:
        raise SessionError(
            f"{path.name} was saved by a newer PlotLab (session version {version}); "
            f"this PlotLab reads version {VERSION}. Please update PlotLab."
        )
    if version < 1:
        raise SessionError(f"{path.name}: unknown session version {version}.")
    for key, kind in (("import", dict), ("plot", dict), ("formula", dict), ("fit", dict)):
        if not isinstance(state.get(key), kind):
            raise SessionError(f"{path.name} is incomplete: the {key!r} part is missing.")
    return state


def data_candidates(state: dict, session_path: str | Path) -> list[Path]:
    """Where the data file may be: the absolute path, then next to the session."""
    data = state.get("data") or {}
    out = []
    if data.get("path"):
        out.append(Path(data["path"]))
    if data.get("relative"):
        out.append((Path(session_path).resolve().parent / data["relative"]).resolve())
    return out


def find_data_file(state: dict, session_path: str | Path) -> Path | None:
    """The data file of the session, or None if it is in neither place."""
    for p in data_candidates(state, session_path):
        if p.is_file():
            return p
    return None


# ---------------------------------------------------------------- dict -> state


@dataclass
class Restored:
    """What happened while a session was applied."""

    data_path: Path
    warnings: list[str] = field(default_factory=list)


def apply_session(ctl: PlotController, state: dict, data_path: str | Path) -> Restored:
    """Open ``data_path`` and restore the session ``state`` on ``ctl``.

    What no longer fits the file (missing columns, rows) is left out with a
    warning. Raises LoadError if the file cannot be read at all.
    """
    out = Restored(Path(data_path))
    warn = out.warnings.append
    imp = state["import"]
    options = None
    if imp.get("options"):
        try:
            options = ImportOptions.from_dict(imp["options"])
        except (ValueError, TypeError) as e:
            warn(f"The saved import settings could not be used ({e}); detected ones are used.")
    hidden = tuple(imp.get("hidden_columns") or ())
    try:
        result = ctl.open(data_path, options=options, hidden=hidden)
    except LoadError as e:
        if options is None:
            raise
        warn(
            f"The saved import settings do not fit the file any more ({e}); "
            "the detected settings are used instead."
        )
        result = ctl.open(data_path, hidden=hidden)
    out.warnings += [w for w in result.warnings if w not in out.warnings]
    ctl.show_empty = bool(imp.get("show_empty", False))
    columns = set(ctl.loaded.data.columns)

    fc, ft = ctl.formula, ctl.fit
    fst = state["formula"]
    # formula columns first: the plot and the formula may use them
    from plotlab.gui.formula_controller import ROW, FormulaColumn, Parameter

    fc.columns_made = []
    for c in fst.get("columns") or []:
        try:
            fc.columns_made.append(
                FormulaColumn(
                    str(c["name"]),
                    str(c.get("unit") or ""),
                    str(c["text"]),
                    str(c.get("mode") or "latex"),
                    {str(k): float(v) for k, v in (c.get("parameters") or {}).items()},
                    {str(k): str(v) for k, v in (c.get("aliases") or {}).items()},
                )
            )
        except (KeyError, TypeError, ValueError):
            warn("A saved formula column is incomplete and was left out.")
    out.warnings += fc.reapply_columns()
    made = set(ctl.loaded.data.columns) - columns
    fc.columns_made = [c for c in fc.columns_made if c.name in made]
    columns |= made

    # plot settings
    try:
        spec = PlotSpec.from_dict(state["plot"])
    except (TypeError, ValueError) as e:
        warn(f"The saved plot settings could not be used ({e}).")
        spec = ctl.spec
    wanted = _mapping_columns(spec)
    missing = [c for c in wanted if c not in columns]
    hidden_now = columns - set(ctl.columns())
    if missing:
        warn(f"Not in the file any more, left out of the plot: {', '.join(missing)}.")
    if spec.plot_type not in _plot_types():
        warn(f"Unknown plot type {spec.plot_type!r}; line is used.")
        spec = spec.with_changes(plot_type="line")
    shown = ctl._keep_valid(spec)
    lost_to_hiding = [c for c in wanted if c in columns and c in hidden_now]
    if lost_to_hiding:
        warn(f"Hidden by the import settings, left out of the plot: {', '.join(lost_to_hiding)}.")
    if spec.ys and not shown.ys:
        shown = ctl._mapping_only(shown)
        warn("None of the saved Y columns is left; the default columns are shown.")
    ctl.spec = shown

    # formula
    fc.alias_edits = {}
    for col, alias in (fst.get("aliases") or {}).items():
        if col in columns:
            fc.alias_edits[str(col)] = str(alias)
        elif col != ROW:
            warn(f"The name {alias!r} was given to {col!r}, which is not in the file any more.")
    fc.params = {}
    for p in fst.get("parameters") or []:
        try:
            fc.params[str(p["name"])] = Parameter(
                str(p["name"]), float(p["value"]), float(p["min"]), float(p["max"])
            )
        except (KeyError, TypeError, ValueError):
            warn("A saved parameter is incomplete and was left out.")
    curve = fst.get("curve") or {}
    fc.show_curve = bool(curve.get("show", False))
    fc.on_grid = bool(curve.get("on_grid", False))
    fc.grid_points = int(curve.get("grid_points", fc.grid_points))
    fc.set_formula(str(fst.get("text") or ""), str(fst.get("mode") or "latex"))
    if fc.error:
        warn(f"The saved formula has a problem now: {fc.error}")

    # fit
    fit = state["fit"]
    ft.result = None
    ft._key = None
    ft.fixed = {str(n) for n in fit.get("fixed") or []}
    ft.bounds = {}
    for name, pair in (fit.get("bounds") or {}).items():
        lo, hi = pair
        ft.bounds[str(name)] = (
            -np.inf if lo is None else float(lo),
            np.inf if hi is None else float(hi),
        )
    ft.show_fit = bool(fit.get("show_fit", True))
    ft.show_residuals = bool(fit.get("show_residuals", False))
    ft.range_by = "rows" if fit.get("range_by") == "rows" else "x"
    ft.x_range = tuple(_x_from_json(v) for v in (fit.get("x_range") or [None, None]))
    rows = [None if v is None else int(v) for v in (fit.get("row_range") or [None, None])]
    n = len(ctl.loaded.data)
    if any(v is not None and v > n for v in rows):
        warn(f"The saved fit rows go beyond the {n} rows of the file; they were cut to {n}.")
        rows = [None if v is None else min(v, n) for v in rows]
    ft.row_range = tuple(rows)

    saved = fit.get("result")
    if saved and fc.parsed is not None:
        r = ft.run()
        if not r.ok:
            warn(f"The saved fit could not be repeated: {r.message}")
        else:
            old, new = saved.get("r_squared"), r.r_squared
            if old is not None and np.isfinite(new) and abs(old - new) > 1e-6 * max(1, abs(old)):
                warn(
                    f"The fit gives another result than when the session was saved "
                    f"(R² {new:.6g}, saved {old:.6g}); the data may have changed."
                )
    return out


# ---------------------------------------------------------------- helpers


def _mapping_columns(spec: PlotSpec) -> list[str]:
    out = []
    for name in MAPPING_FIELDS:
        v = getattr(spec, name)
        for c in v if isinstance(v, tuple | list) else [v]:
            if c is not None and c not in out:
                out.append(c)
    return out


def _plot_types() -> set[str]:
    from plotlab.plotting import PLOT_TYPES

    return set(PLOT_TYPES)


def _num(v) -> float | None:
    """JSON has no NaN or infinity: those become null."""
    if v is None:
        return None
    v = float(v)
    return v if np.isfinite(v) else None


def _x_to_json(v) -> Any:
    if v is None:
        return None
    if isinstance(v, np.datetime64):
        return {"datetime": str(pd.Timestamp(v).isoformat())}
    return float(v)


def _x_from_json(v) -> Any:
    if v is None:
        return None
    if isinstance(v, dict) and "datetime" in v:
        return pd.Timestamp(v["datetime"]).to_datetime64().astype("datetime64[ns]")
    return float(v)


def _result_to_json(ft) -> dict | None:
    r = ft.current_result()
    if r is None:
        return None
    return {
        "target": ft.target,
        "fitted": list(r.fitted),
        "values": {k: _num(v) for k, v in r.values.items()},
        "stderr": {k: _num(v) for k, v in r.stderr.items()},
        "r_squared": _num(r.r_squared),
        "rmse": _num(r.rmse),
        "n_points": r.n_points,
        "warnings": list(r.warnings),
    }
