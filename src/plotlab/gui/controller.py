"""The GUI's logic, without Qt: what file is open, how it was imported, what to plot.

The windows only translate widget changes into calls on :class:`PlotController`
and show what it returns, so everything here is tested without a window.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
from matplotlib.figure import Figure

from plotlab.formula import FormulaError
from plotlab.loaders import (
    DetectionReport,
    ImportOptions,
    ImportPreset,
    LoadedData,
    LoadError,
    PresetStore,
    detect_options,
    load_file,
)
from plotlab.loaders import is_text_format as _is_text_format
from plotlab.plotting import (
    DOWNSAMPLED_TYPES,
    ERRORBAR_TYPES,
    MAPPING_FIELDS,
    MAX_DISPLAY_POINTS,
    PLOT_TYPES,
    XYZ_TYPES,
    PlotSpec,
    RenderResult,
    render,
)

PREVIEW_ROWS = 100


@dataclass
class OpenResult:
    """What happened when a file was opened, for the status bar."""

    path: Path
    preset: str | None = None  # name of the preset that was applied
    warnings: list[str] = field(default_factory=list)


class PlotController:
    def __init__(
        self, presets: PresetStore | None = None, max_points: int = MAX_DISPLAY_POINTS
    ) -> None:
        self.presets = presets
        self.max_points = max_points
        self.path: Path | None = None
        self.loaded: LoadedData | None = None
        self.options: ImportOptions | None = None  # text files only
        self.detected: ImportOptions | None = None
        self.report: DetectionReport | None = None
        self.preset_name: str | None = None
        self.hidden: tuple[str, ...] = ()  # columns the user chose to hide
        self.show_empty = False  # show hidden and empty columns
        self.spec = PlotSpec()
        from plotlab.gui.formula_controller import FormulaController

        self.formula = FormulaController(self)
        from plotlab.gui.fit_controller import FitController

        self.fit = FitController(self)

    # ------------------------------------------------------------ files

    @property
    def is_text(self) -> bool:
        return self.path is not None and _is_text_format(self.path)

    def open(
        self,
        path: str | Path,
        options: ImportOptions | None = None,
        hidden: tuple[str, ...] | None = None,
    ) -> OpenResult:
        """Load a file. On error the previous file stays open and LoadError is raised.

        ``options`` / ``hidden`` (from a session) replace the preset and detection.
        """
        path = Path(path)
        detected = report = None
        preset = None
        if _is_text_format(path):
            if self.presets is not None and options is None:
                preset = self.presets.match(path)
            try:
                detected, report = detect_options(path)
            except LoadError:
                if preset is None and options is None:
                    raise
            if options is None:
                options = preset.options if preset else detected
        else:
            options = None
        loaded = load_file(path, options)
        self.path, self.loaded, self.options = path, loaded, options
        self.detected, self.report = detected, report
        self.preset_name = preset.name if preset else None
        self.hidden = preset.hidden_columns if preset else ()
        if hidden is not None:
            self.hidden = tuple(hidden)
        self.formula.forget_file()
        self.fit.clear_range()
        # a new file: new mapping and labels; plot type, grid and legend stay
        old = self.spec
        self.spec = self.default_spec(
            PlotSpec(plot_type=old.plot_type, grid=old.grid, legend=old.legend)
        )
        if preset and preset.remember and preset.mapping:
            self.spec = self._with_mapping(self.spec, preset.mapping)
        return OpenResult(path, self.preset_name, list(loaded.meta.warnings))

    def preview(self, options: ImportOptions) -> LoadedData:
        """Read the current file with other options, without changing anything."""
        if self.path is None:
            raise LoadError("No file is open.")
        return load_file(self.path, options)

    def apply_options(
        self, options: ImportOptions, hidden: tuple[str, ...] | None = None
    ) -> OpenResult:
        """Re-read the current text file with ``options``; keeps the mapping where possible.

        ``hidden`` replaces the hidden columns (``None`` keeps them).
        """
        if self.path is None:
            raise LoadError("No file is open.")
        loaded = load_file(self.path, options)
        self.loaded, self.options = loaded, options
        warnings = list(loaded.meta.warnings) + self.formula.reapply_columns()
        if hidden is not None:
            self.hidden = tuple(hidden)
        active = self.active_preset()
        if active is not None and (
            active.options != options or active.hidden_columns != self.hidden
        ):
            self.preset_name = None
        self.spec = self._keep_valid(self.spec)
        if not self.spec.ys:  # the columns were renamed: start from the default mapping
            self.spec = self._mapping_only(self.spec)
        return OpenResult(self.path, self.preset_name, warnings)

    # ------------------------------------------------------------ presets

    def preset_list(self) -> list[ImportPreset]:
        return self.presets.presets() if self.presets is not None else []

    def active_preset(self) -> ImportPreset | None:
        if self.presets is None or self.preset_name is None:
            return None
        return self.presets.get(self.preset_name)

    def save_preset(
        self,
        name: str,
        pattern: str,
        options: ImportOptions,
        hidden: tuple[str, ...] = (),
        remember: bool = False,
    ) -> ImportPreset:
        """Save options + hidden columns (+ the current mapping) under ``name``."""
        if self.presets is None:
            raise ValueError("No preset store.")
        name, pattern = name.strip(), pattern.strip()
        if not name or not pattern:
            raise ValueError("A preset needs a name and a file pattern.")
        return self.presets.save(
            name,
            pattern,
            options,
            hidden_columns=tuple(hidden),
            remember=remember,
            mapping=self.mapping() if remember else None,
        )

    def remember(self, pattern: str) -> ImportPreset:
        """ "Remember for this pattern": the current options, hidden columns and mapping.

        Updates the preset in use if it has this pattern, otherwise saves a preset
        named after the pattern. From then on every mapping change is stored in it.
        """
        if self.options is None:
            raise ValueError("Only text files have import settings to remember.")
        pattern = pattern.strip()
        active = self.active_preset()
        name = active.name if active and active.pattern == pattern else pattern
        p = self.save_preset(name, pattern, self.options, self.hidden, remember=True)
        self.preset_name = p.name
        return p

    def forget(self) -> None:
        """Stop remembering the mapping in the preset in use (the preset itself stays)."""
        active = self.active_preset()
        if active is not None and active.remember:
            self.presets.update(active.name, remember=False, mapping=None)

    def mapping(self) -> dict:
        d = self.spec.to_dict()
        return {k: d[k] for k in MAPPING_FIELDS}

    def _store_mapping(self) -> None:
        active = self.active_preset()
        if active is not None and active.remember and active.mapping != self.mapping():
            self.presets.update(active.name, mapping=self.mapping())

    def _with_mapping(self, spec: PlotSpec, mapping: dict) -> PlotSpec:
        """``spec`` with a remembered mapping, if its columns still exist."""
        remembered = PlotSpec.from_dict(mapping)
        changes = {k: getattr(remembered, k) for k in MAPPING_FIELDS if k in mapping}
        candidate = self._keep_valid(spec.with_changes(**changes))
        return candidate if candidate.ys else spec

    def delete_preset(self, name: str) -> None:
        if self.presets is not None:
            self.presets.delete(name)

    def default_pattern(self) -> str:
        """``*.xy`` for ``xrd_pattern.xy``: the suggested pattern for a new preset."""
        return f"*{self.path.suffix.lower()}" if self.path and self.path.suffix else "*"

    # ------------------------------------------------------------ columns

    def columns(self) -> list[str]:
        """Visible columns: without empty and hidden ones unless ``show_empty`` is on."""
        if self.loaded is None:
            return []
        cols = self.loaded.columns(show_empty=self.show_empty)
        if self.show_empty:
            return cols
        return [c for c in cols if c not in self.hidden]

    def plottable_columns(self) -> list[str]:
        """Numeric or date columns: usable as X."""
        if self.loaded is None:
            return []
        df = self.loaded.data
        return [
            c
            for c in self.columns()
            if pd.api.types.is_numeric_dtype(df[c]) or pd.api.types.is_datetime64_any_dtype(df[c])
        ]

    def numeric_columns(self) -> list[str]:
        """Numeric columns: usable as Y, color by, Z and error bars."""
        if self.loaded is None:
            return []
        df = self.loaded.data
        return [
            c
            for c in self.columns()
            if pd.api.types.is_numeric_dtype(df[c]) and not pd.api.types.is_bool_dtype(df[c])
        ]

    def label(self, column: str) -> str:
        """Column name with its unit, for lists and axis labels: ``AV Force (kN)``."""
        return self.loaded.axis_label(column) if self.loaded is not None else column

    def set_show_empty(self, show: bool) -> None:
        self.show_empty = show
        self.spec = self._keep_valid(self.spec)

    def preview_table(self, n: int = PREVIEW_ROWS) -> pd.DataFrame:
        if self.loaded is None:
            return pd.DataFrame()
        return self.loaded.data[self.columns()].head(n)

    # ------------------------------------------------------------ plot spec

    def _mapping_only(self, spec: PlotSpec) -> PlotSpec:
        """Default X / Y for the current columns, keeping every other setting of ``spec``."""
        d = self.default_spec(spec)
        return spec.with_changes(x=d.x, ys=d.ys, color_by=None, z=d.z, xerr=None, yerr=None)

    def default_spec(self, keep: PlotSpec | None = None) -> PlotSpec:
        """Default X / Y (see :func:`default_mapping`); other settings come from ``keep``."""
        base = (keep or PlotSpec()).with_changes(
            x=None,
            ys=(),
            color_by=None,
            z=None,
            xerr=None,
            yerr=None,
            xlabel="",
            ylabel="",
            xlim=(None, None),
            ylim=(None, None),
        )
        if self.loaded is None:
            return base
        x, ys = default_mapping(self.loaded, self.columns())
        return self._default_z(base.with_changes(x=x, ys=ys))

    def _default_z(self, spec: PlotSpec) -> PlotSpec:
        """Heatmap / contour without Z: take the first measured column not used as X or Y."""
        if spec.plot_type not in XYZ_TYPES or spec.z or self.loaded is None:
            return spec
        used = {spec.x, *spec.ys[:1]}
        numeric = [c for c in self.numeric_columns() if c not in used]
        measured = [
            c
            for c in numeric
            if not is_counter(self.loaded.data[c], c) and not is_time_column(self.loaded, c)
        ]
        pool = measured or numeric
        return spec.with_changes(z=pool[0]) if pool else spec

    def update_spec(self, **changes) -> PlotSpec:
        if "plot_type" in changes and changes["plot_type"] not in PLOT_TYPES:
            raise ValueError(f"Unknown plot type {changes['plot_type']!r}.")
        if "ys" in changes:
            changes["ys"] = tuple(changes["ys"])
        self.spec = self._keep_valid(self.spec.with_changes(**changes))
        if "plot_type" in changes:
            self.spec = self._default_z(self.spec)
        if any(k in MAPPING_FIELDS for k in changes):
            self._store_mapping()
        return self.spec

    def _keep_valid(self, spec: PlotSpec) -> PlotSpec:
        cols = set(self.columns())
        return spec.with_changes(
            x=spec.x if spec.x in cols else None,
            ys=tuple(c for c in spec.ys if c in cols),
            color_by=spec.color_by if spec.color_by in cols else None,
            z=spec.z if spec.z in cols else None,
            xerr=spec.xerr if spec.xerr in cols else None,
            yerr=spec.yerr if spec.yerr in cols else None,
        )

    def render(self, fig: Figure) -> RenderResult:
        if self.loaded is None:
            fig.clear()
            return RenderResult()
        overlays = []
        problems = []
        try:
            curve = self.formula.curve()
        except FormulaError as e:
            curve = None
            problems.append(f"Formula curve: {e}")
        if curve is not None:
            overlays.append(curve)
        residuals = None
        try:
            fitted = self.fit.curve()
            residuals = self.fit.residual_curve()
        except FormulaError as e:
            fitted = None
            problems.append(f"Fit curve: {e}")
        if fitted is not None:
            overlays.append(fitted)
        result = render(
            fig,
            self.loaded.data,
            self.effective_spec(),
            self.label,
            self.max_points,
            overlays=overlays,
            residuals=residuals,
        )
        result.warnings += problems
        return result

    def effective_spec(self) -> PlotSpec:
        """The spec without settings the plot type does not use (their controls are
        disabled in the window). They stay in ``self.spec`` for switching back."""
        s, kind = self.spec, self.spec.plot_type
        return s.with_changes(
            color_by=s.color_by if kind in DOWNSAMPLED_TYPES else None,
            z=s.z if kind in XYZ_TYPES else None,
            xerr=s.xerr if kind in ERRORBAR_TYPES and kind != "bar" else None,
            yerr=s.yerr if kind in ERRORBAR_TYPES else None,
        )

    # ------------------------------------------------------------ status

    def describe(self) -> str:
        """One line for the status bar / file label."""
        if self.loaded is None or self.path is None:
            return "No file open."
        df = self.loaded.data
        hidden = len(df.columns) - len(self.columns())
        text = f"{self.path.name}: {len(df):,} rows, {len(self.columns())} columns"
        if hidden:
            text += f" ({hidden} hidden)"
        if self.preset_name:
            text += f", preset {self.preset_name!r}"
        return text


# ---------------------------------------------------------------- default mapping

_COUNTER_NAME = re.compile(r"^(nr|no|num|number|index|idx|#|n|row|point|pt)\.?$", re.IGNORECASE)
_GENERIC_NAME = re.compile(r"^(col\d+|unnamed: ?\d+|)$", re.IGNORECASE)
_TIME_NAME = re.compile(
    r"(\btime\b|timestamp|\bzeit\b|\belapsed\b|\b(hour|minute|day|month|year|date)s?\b)",
    re.IGNORECASE,
)


def is_counter(s: pd.Series, name: str = "") -> bool:
    """A row counter: named like one (``Nr.``, ``No``, ``Index``, ``#``), or an
    unnamed column (``col1``, ``Unnamed: 0``) of integers going up by 1.

    A *named* column of 1, 2, 3, ... is not a counter: it may be a real X
    (for example a temperature stepped by 1 K).
    """
    if _COUNTER_NAME.match(name.strip()):
        return True
    if not _GENERIC_NAME.match(name.strip()):
        return False
    if not pd.api.types.is_integer_dtype(s):
        return False
    v = s.to_numpy(dtype=float, na_value=np.nan)
    if len(v) < 3 or not np.isfinite(v).all() or not (v == np.round(v)).all():
        return False
    return bool((np.diff(v) == 1).all())


def is_time_column(loaded: LoadedData, name: str) -> bool:
    """Time stamps and time columns: datetime dtype, derived time columns, time-like names."""
    s = loaded.data[name]
    if pd.api.types.is_datetime64_any_dtype(s):
        return True
    if name in loaded.meta.derived_columns:
        return True
    return bool(_TIME_NAME.search(name))


def default_mapping(loaded: LoadedData, columns: list[str]) -> tuple[str | None, tuple[str, ...]]:
    """X and Y for a newly opened file. The result always draws something.

    * A date/datetime column, if there is one, is X.
    * Otherwise X and Y are the first two *measured* columns: numeric, at least
      two values, not a row counter (``Nr.``), not a time stamp or time column
      (``Time Stamp (sec)``, ``Relative time (s)``, ``Elapsed (s)``) and not a
      column plotlab derived. Y must have values where X has values.
    * Fallbacks: any numeric columns; with a single one, Y against the row number.
    """
    df = loaded.data

    def finite(c: str) -> np.ndarray:
        return np.isfinite(df[c].to_numpy(dtype=float, na_value=np.nan))

    numeric = [
        c
        for c in columns
        if pd.api.types.is_numeric_dtype(df[c])
        and not pd.api.types.is_bool_dtype(df[c])
        and finite(c).sum() >= 2
    ]
    measured = [c for c in numeric if not is_counter(df[c], c) and not is_time_column(loaded, c)]
    dates = [c for c in columns if pd.api.types.is_datetime64_any_dtype(df[c])]

    def pick_y(x: str | None, candidates: list[str]) -> str | None:
        for y in candidates:
            if y == x:
                continue
            ok = finite(y)
            if x is not None and x in numeric:
                ok &= finite(x)
            elif x is not None:
                ok &= df[x].notna().to_numpy()
            if ok.sum() >= 1:
                return y
        return None

    for pool in (measured, numeric):
        if dates:
            y = pick_y(dates[0], pool)
            if y:
                return dates[0], (y,)
            continue
        for x in pool:
            y = pick_y(x, pool)
            if y:
                return x, (y,)
    if numeric:
        return None, (numeric[0],)
    return None, ()
