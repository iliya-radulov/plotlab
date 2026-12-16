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
import math
import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd

from plotlab.loaders import ImportOptions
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


# ---------------------------------------------------------------- checking a session file

MAX_FILE_BYTES = 20_000_000  # a session is a few kB; anything this big is not one
MAX_NAME = 200  # column, parameter and alias names
MAX_TEXT = 2000  # formula text (the formula parser has the same limit)
MAX_LABEL = 1000  # titles, axis labels, units, messages
MAX_PATH = 4096
MAX_COLUMNS = 10_000  # column lists (names, hidden columns, plotted Ys)
MAX_PARAMS = 200  # parameters, bounds, fit values
MAX_FORMULA_COLUMNS = 200
MAX_ROWS = 10**9
MAX_ABS = 1e300


class _Invalid(Exception):
    def __init__(self, where: str, problem: str):
        super().__init__(f"{where or '/'}: {problem}")
        self.where, self.problem = where, problem


def _kind(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true/false"
    if isinstance(v, int | float):
        return "a number"
    if isinstance(v, str):
        return "text"
    if isinstance(v, list):
        return "a list"
    if isinstance(v, dict):
        return "an object"
    return type(v).__name__


def _text(max_len: int = MAX_NAME, null: bool = False, choices: tuple[str, ...] = ()):
    def check(v, where):
        if v is None and null:
            return None
        if not isinstance(v, str):
            raise _Invalid(where, f"expected text, found {_kind(v)}")
        if len(v) > max_len:
            raise _Invalid(where, f"text longer than {max_len} characters")
        if choices and v not in choices:
            raise _Invalid(where, f"expected one of {', '.join(map(repr, choices))}")
        return v

    return check


def _number(null: bool = False):
    def check(v, where):
        if v is None and null:
            return None
        if isinstance(v, bool) or not isinstance(v, int | float):
            raise _Invalid(where, f"expected a number, found {_kind(v)}")
        try:
            f = float(v)
        except OverflowError:
            f = math.inf
        if not math.isfinite(f) or abs(f) > MAX_ABS:
            raise _Invalid(where, "number too large or not finite")
        return f

    return check


def _integer(lo: int, hi: int, null: bool = False):
    def check(v, where):
        if v is None and null:
            return None
        if isinstance(v, bool) or not isinstance(v, int):
            raise _Invalid(where, f"expected a whole number, found {_kind(v)}")
        if not lo <= v <= hi:
            raise _Invalid(where, f"expected a whole number from {lo} to {hi}")
        return v

    return check


def _boolean(v, where):
    if not isinstance(v, bool):
        raise _Invalid(where, f"expected true or false, found {_kind(v)}")
    return v


def _list(item, max_len: int, length: int | None = None, null: bool = False):
    def check(v, where):
        if v is None and null:
            return None
        if not isinstance(v, list):
            raise _Invalid(where, f"expected a list, found {_kind(v)}")
        if length is not None and len(v) != length:
            raise _Invalid(where, f"expected a list of {length} items")
        if len(v) > max_len:
            raise _Invalid(where, f"list longer than {max_len} items")
        return [item(x, f"{where}/{i}") for i, x in enumerate(v)]

    return check


def _mapping(value, max_len: int, key=None):
    key = key or _text(MAX_NAME)

    def check(v, where):
        if not isinstance(v, dict):
            raise _Invalid(where, f"expected an object, found {_kind(v)}")
        if len(v) > max_len:
            raise _Invalid(where, f"more than {max_len} entries")
        return {key(k, f"{where}/{k[:40]}"): value(x, f"{where}/{k[:40]}") for k, x in v.items()}

    return check


def _record(fields: dict, required: tuple[str, ...] = (), null: bool = False):
    """An object with known keys; unknown keys are dropped, missing ones left out."""

    def check(v, where):
        if v is None and null:
            return None
        if not isinstance(v, dict):
            raise _Invalid(where, f"expected an object, found {_kind(v)}")
        for k in required:
            if k not in v:
                raise _Invalid(f"{where}/{k}", "missing")
        return {k: fields[k](x, f"{where}/{k}") for k, x in v.items() if k in fields}

    return check


def _x_value(v, where):
    """A fit range end: null, a number, or {"datetime": ISO text}."""
    if v is None:
        return None
    if isinstance(v, dict):
        text = _record({"datetime": _text(64)}, required=("datetime",))(v, where)["datetime"]
        try:
            pd.Timestamp(text)
        except (ValueError, TypeError, OverflowError):
            raise _Invalid(f"{where}/datetime", "not a date and time") from None
        return {"datetime": text}
    return _number()(v, where)


_NAME = _text(MAX_NAME)
_NAMES = _list(_NAME, MAX_COLUMNS)
_LIMITS = _list(_number(null=True), 2, length=2)
_ROW = _integer(0, MAX_ROWS, null=True)
_PARAMS = _mapping(_number(), MAX_PARAMS)

_OPTIONS = _record(
    {
        "encoding": _text(40),
        "delimiter": _text(20),
        "decimal": _text(1, choices=(".", ",")),
        "skip_rows": _integer(0, MAX_ROWS),
        "header_row": _integer(1, MAX_ROWS, null=True),
        "units_row": _integer(1, MAX_ROWS, null=True),
        "comment_prefix": _text(20, null=True),
        "skip_footer": _integer(0, MAX_ROWS),
        "column_names": _list(_NAME, MAX_COLUMNS, null=True),
        "quotechar": _text(1, null=True),
        "parse_dates": _NAMES,
        "combine_date_time": _list(_NAME, 2, length=2, null=True),
    },
    null=True,
)

_SCHEMA = _record(
    {
        "app": _text(20),
        "version": _integer(1, VERSION),
        "saved": _text(64, null=True),
        "data": _record(
            {
                "path": _text(MAX_PATH, null=True),
                "relative": _text(MAX_PATH, null=True),
                "format": _text(50, null=True),
            },
            null=True,
        ),
        "import": _record(
            {
                "options": _OPTIONS,
                "hidden_columns": _NAMES,
                "show_empty": _boolean,
            }
        ),
        "plot": _record(
            {
                "plot_type": _text(50),
                "x": _text(MAX_NAME, null=True),
                "ys": _NAMES,
                "color_by": _text(MAX_NAME, null=True),
                "z": _text(MAX_NAME, null=True),
                "xerr": _text(MAX_NAME, null=True),
                "yerr": _text(MAX_NAME, null=True),
                "levels": _integer(1, 1000),
                "title": _text(MAX_LABEL),
                "xlabel": _text(MAX_LABEL),
                "ylabel": _text(MAX_LABEL),
                "xlog": _boolean,
                "ylog": _boolean,
                "xlim": _LIMITS,
                "ylim": _LIMITS,
                "grid": _boolean,
                "legend": _boolean,
            }
        ),
        "formula": _record(
            {
                "text": _text(MAX_TEXT),
                "mode": _text(10, choices=("latex", "text")),
                "aliases": _mapping(_NAME, MAX_COLUMNS),
                "parameters": _list(
                    _record(
                        {"name": _NAME, "value": _number(), "min": _number(), "max": _number()},
                        required=("name", "value", "min", "max"),
                    ),
                    MAX_PARAMS,
                ),
                "curve": _record(
                    {
                        "show": _boolean,
                        "on_grid": _boolean,
                        "grid_points": _integer(2, 100_000),
                    }
                ),
                "columns": _list(
                    _record(
                        {
                            "name": _NAME,
                            "unit": _text(MAX_LABEL, null=True),
                            "text": _text(MAX_TEXT),
                            "mode": _text(10, choices=("latex", "text")),
                            "parameters": _PARAMS,
                            "aliases": _mapping(_NAME, MAX_COLUMNS),
                        },
                        required=("name", "text"),
                    ),
                    MAX_FORMULA_COLUMNS,
                ),
            }
        ),
        "fit": _record(
            {
                "fixed": _list(_NAME, MAX_PARAMS),
                "bounds": _mapping(_LIMITS, MAX_PARAMS),
                "range_by": _text(10, choices=("x", "rows")),
                "x_range": _list(_x_value, 2, length=2),
                "row_range": _list(_ROW, 2, length=2),
                "show_fit": _boolean,
                "show_residuals": _boolean,
                "result": _record(
                    {
                        "target": _text(MAX_NAME, null=True),
                        "fitted": _list(_NAME, MAX_PARAMS),
                        "values": _mapping(_number(null=True), MAX_PARAMS),
                        "stderr": _mapping(_number(null=True), MAX_PARAMS),
                        "r_squared": _number(null=True),
                        "rmse": _number(null=True),
                        "n_points": _integer(0, MAX_ROWS),
                        "warnings": _list(_text(MAX_LABEL), 100),
                    },
                    null=True,
                ),
            }
        ),
    },
    required=("app", "version", "import", "plot", "formula", "fit"),
)


def validate(state, name: str = "session") -> dict:
    """Check types and ranges of a session; returns a cleaned copy (unknown keys dropped).

    Raises SessionError naming the JSON path of the first problem, e.g.
    ``/formula/parameters/0/value``.
    """
    try:
        return _SCHEMA(state, "")
    except _Invalid as e:
        raise SessionError(
            f"{name} is damaged at {e.where or '/'}: {e.problem}. Nothing was changed."
        ) from None


# ---------------------------------------------------------------- reading


def read_session(path: str | Path) -> dict:
    """Read and check a session file. Raises SessionError (and nothing else)."""
    path = Path(path)
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            raise SessionError(f"{path.name} is too large to be a PlotLab session.")
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise SessionError(f"The session file {path} does not exist.") from None
    except (OSError, UnicodeDecodeError, ValueError) as e:
        raise SessionError(f"Cannot read {path.name}: {e}") from None
    try:
        state = json.loads(text)
    except json.JSONDecodeError as e:
        raise SessionError(
            f"{path.name} is not a valid session file (broken JSON at line {e.lineno}, "
            f"column {e.colno}: {e.msg})."
        ) from None
    except (RecursionError, ValueError) as e:
        raise SessionError(f"{path.name} is not a valid session file ({e}).") from None
    if not isinstance(state, dict) or state.get("app") != APP or "version" not in state:
        raise SessionError(f"{path.name} is not a PlotLab session file.")
    version = state["version"]
    if not isinstance(version, int) or isinstance(version, bool):
        raise SessionError(f"{path.name}: the version {version!r:.40} is not a number.")
    if version > VERSION:
        raise SessionError(
            f"{path.name} was saved by a newer PlotLab (session version {version}); "
            f"this PlotLab reads version {VERSION}. Please update PlotLab."
        )
    if version < 1:
        raise SessionError(f"{path.name}: unknown session version {version}.")
    for key in ("import", "plot", "formula", "fit"):
        if not isinstance(state.get(key), dict):
            raise SessionError(f"{path.name} is incomplete: the {key!r} part is missing.")
    return validate(state, path.name)


def data_candidates(state: dict, session_path: str | Path) -> list[Path]:
    """Where the data file may be: the absolute path, then next to the session."""
    data = state.get("data") or {}
    out = []
    try:
        if data.get("path"):
            out.append(Path(data["path"]))
        if data.get("relative"):
            out.append((Path(session_path).resolve().parent / data["relative"]).resolve())
    except (OSError, ValueError, TypeError, RuntimeError):
        pass  # an impossible path is simply not found
    return out


def find_data_file(state: dict, session_path: str | Path) -> Path | None:
    """The data file of the session, or None if it is in neither place."""
    for p in data_candidates(state, session_path):
        try:
            if p.is_file():
                return p
        except (OSError, ValueError):
            continue
    return None


# ---------------------------------------------------------------- dict -> state


@dataclass
class Restored:
    """What happened while a session was applied."""

    data_path: Path
    warnings: list[str] = field(default_factory=list)


def apply_session(ctl: PlotController, state: dict, data_path: str | Path) -> Restored:
    """Open ``data_path`` and restore the session ``state`` on ``ctl``.

    ``state`` is checked with :func:`validate` first (SessionError if damaged).
    What no longer fits the file (missing columns, rows) is left out with a
    warning. A part (plot, formula, formula columns, fit) that cannot be restored
    is left at its defaults with a warning. Raises LoadError if the data file
    cannot be read at all.
    """
    state = validate(state)
    out = Restored(Path(data_path))
    warn = out.warnings.append
    _apply_import(ctl, state["import"], data_path, warn)
    parts = (
        ("formula columns", _apply_formula_columns, _reset_formula_columns),
        ("plot settings", _apply_plot, _reset_plot),
        ("formula", _apply_formula, _reset_formula),
        ("fit", _apply_fit, _reset_fit),
    )
    for label, apply, reset in parts:
        try:
            apply(ctl, state, warn)
        except Exception as e:  # noqa: BLE001 - one damaged part must not stop the rest
            warn(f"The {label} could not be restored ({type(e).__name__}: {e}); defaults are used.")
            try:
                reset(ctl)
            except Exception:  # noqa: BLE001
                pass
    return out


def _apply_import(ctl, imp: dict, data_path, warn) -> None:
    options = None
    if imp.get("options"):
        try:
            options = ImportOptions.from_dict(imp["options"])
            problems = options.problems()
            if problems:
                raise ValueError(" ".join(problems))
        except (ValueError, TypeError) as e:
            options = None
            warn(f"The saved import settings could not be used ({e}); detected ones are used.")
    hidden = tuple(imp.get("hidden_columns") or ())
    try:
        result = ctl.open(data_path, options=options, hidden=hidden)
    except Exception as e:  # noqa: BLE001 - try again with the detected settings
        if options is None:
            raise
        warn(
            f"The saved import settings do not fit the file any more ({e}); "
            "the detected settings are used instead."
        )
        result = ctl.open(data_path, hidden=hidden)
    for w in result.warnings:
        warn(w)
    ctl.show_empty = bool(imp.get("show_empty", False))


def _apply_formula_columns(ctl, state: dict, warn) -> None:
    from plotlab.gui.formula_controller import FormulaColumn

    fc = ctl.formula
    before = set(ctl.loaded.data.columns)
    fc.columns_made = [
        FormulaColumn(
            c["name"],
            c.get("unit") or "",
            c["text"],
            c.get("mode") or "latex",
            dict(c.get("parameters") or {}),
            dict(c.get("aliases") or {}),
        )
        for c in state["formula"].get("columns") or []
    ]
    for w in fc.reapply_columns():
        warn(w)
    made = set(ctl.loaded.data.columns) - before
    fc.columns_made = [c for c in fc.columns_made if c.name in made]


def _reset_formula_columns(ctl) -> None:
    fc = ctl.formula
    for c in list(fc.columns_made):
        if c.name in ctl.loaded.data.columns:
            fc.remove_column(c.name)
    fc.columns_made = []


def _apply_plot(ctl, state: dict, warn) -> None:
    spec = PlotSpec.from_dict(state["plot"])
    columns = set(ctl.loaded.data.columns)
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


def _reset_plot(ctl) -> None:
    ctl.spec = ctl.default_spec()


def _apply_formula(ctl, state: dict, warn) -> None:
    from plotlab.gui.formula_controller import ROW, Parameter

    fc, fst = ctl.formula, state["formula"]
    columns = set(ctl.loaded.data.columns)
    fc.alias_edits = {}
    for col, alias in (fst.get("aliases") or {}).items():
        if col in columns:
            fc.alias_edits[col] = alias
        elif col != ROW:
            warn(f"The name {alias!r} was given to {col!r}, which is not in the file any more.")
    fc.params = {
        p["name"]: Parameter(p["name"], p["value"], p["min"], p["max"])
        for p in fst.get("parameters") or []
    }
    curve = fst.get("curve") or {}
    fc.show_curve = curve.get("show", False)
    fc.on_grid = curve.get("on_grid", False)
    fc.grid_points = curve.get("grid_points", 1000)
    fc.set_formula(fst.get("text") or "", fst.get("mode") or "latex")
    if fc.error:
        warn(f"The saved formula has a problem now: {fc.error}")


def _reset_formula(ctl) -> None:
    fc = ctl.formula
    fc.alias_edits, fc.params = {}, {}
    fc.show_curve, fc.on_grid, fc.grid_points = False, False, 1000
    fc.set_formula("", "latex")


def _apply_fit(ctl, state: dict, warn) -> None:
    ft, fit = ctl.fit, state["fit"]
    _reset_fit(ctl)
    ft.fixed = set(fit.get("fixed") or [])
    ft.bounds = {
        name: (-np.inf if lo is None else lo, np.inf if hi is None else hi)
        for name, (lo, hi) in (fit.get("bounds") or {}).items()
    }
    ft.show_fit = fit.get("show_fit", True)
    ft.show_residuals = fit.get("show_residuals", False)
    ft.range_by = fit.get("range_by", "x")
    ft.x_range = tuple(_x_from_json(v) for v in (fit.get("x_range") or [None, None]))
    rows = list(fit.get("row_range") or [None, None])
    n = len(ctl.loaded.data)
    if any(v is not None and v > n for v in rows):
        warn(f"The saved fit rows go beyond the {n} rows of the file; they were cut to {n}.")
        rows = [None if v is None else min(v, n) for v in rows]
    ft.row_range = tuple(rows)

    saved = fit.get("result")
    if saved and ctl.formula.parsed is not None:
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


def _reset_fit(ctl) -> None:
    ft = ctl.fit
    ft.result, ft._key = None, None
    ft.fixed, ft.bounds = set(), {}
    ft.show_fit, ft.show_residuals = True, False
    ft.range_by = "x"
    ft.clear_range()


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
