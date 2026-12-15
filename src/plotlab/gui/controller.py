"""The GUI's logic, without Qt: what file is open, how it was imported, what to plot.

The windows only translate widget changes into calls on :class:`PlotController`
and show what it returns, so everything here is tested without a window.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
from matplotlib.figure import Figure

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
from plotlab.plotting import MAX_DISPLAY_POINTS, PLOT_TYPES, PlotSpec, RenderResult, render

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
        self.show_empty = False
        self.spec = PlotSpec()

    # ------------------------------------------------------------ files

    @property
    def is_text(self) -> bool:
        return self.path is not None and _is_text_format(self.path)

    def open(self, path: str | Path) -> OpenResult:
        """Load a file. On error the previous file stays open and LoadError is raised."""
        path = Path(path)
        detected = report = None
        options = None
        preset = None
        if _is_text_format(path):
            if self.presets is not None:
                preset = self.presets.match(path)
            try:
                detected, report = detect_options(path)
            except LoadError:
                if preset is None:
                    raise
            options = preset.options if preset else detected
        loaded = load_file(path, options)
        self.path, self.loaded, self.options = path, loaded, options
        self.detected, self.report = detected, report
        self.preset_name = preset.name if preset else None
        # a new file: new mapping and labels; plot type, grid and legend stay
        old = self.spec
        self.spec = self.default_spec(
            PlotSpec(plot_type=old.plot_type, grid=old.grid, legend=old.legend)
        )
        return OpenResult(path, self.preset_name, list(loaded.meta.warnings))

    def preview(self, options: ImportOptions) -> LoadedData:
        """Read the current file with other options, without changing anything."""
        if self.path is None:
            raise LoadError("No file is open.")
        return load_file(self.path, options)

    def apply_options(self, options: ImportOptions) -> OpenResult:
        """Re-read the current text file with ``options``; keeps the mapping where possible."""
        if self.path is None:
            raise LoadError("No file is open.")
        loaded = load_file(self.path, options)
        self.loaded, self.options = loaded, options
        if self.preset_name and self.presets is not None:
            match = self.presets.match(self.path)
            if match is None or match.options != options:
                self.preset_name = None
        self.spec = self._keep_valid(self.spec)
        if not self.spec.ys:  # the columns were renamed: start from the default mapping
            self.spec = self._mapping_only(self.spec)
        return OpenResult(self.path, self.preset_name, list(loaded.meta.warnings))

    # ------------------------------------------------------------ presets

    def preset_list(self) -> list[ImportPreset]:
        return self.presets.presets() if self.presets is not None else []

    def save_preset(self, name: str, pattern: str, options: ImportOptions) -> ImportPreset:
        if self.presets is None:
            raise ValueError("No preset store.")
        name, pattern = name.strip(), pattern.strip()
        if not name or not pattern:
            raise ValueError("A preset needs a name and a file pattern.")
        return self.presets.save(name, pattern, options)

    def delete_preset(self, name: str) -> None:
        if self.presets is not None:
            self.presets.delete(name)

    def default_pattern(self) -> str:
        """``*.xy`` for ``xrd_pattern.xy``: the suggested pattern for a new preset."""
        return f"*{self.path.suffix.lower()}" if self.path and self.path.suffix else "*"

    # ------------------------------------------------------------ columns

    def columns(self) -> list[str]:
        if self.loaded is None:
            return []
        return self.loaded.columns(show_empty=self.show_empty)

    def plottable_columns(self) -> list[str]:
        """Numeric or date columns (text columns cannot be Y)."""
        if self.loaded is None:
            return []
        df = self.loaded.data
        return [
            c
            for c in self.columns()
            if pd.api.types.is_numeric_dtype(df[c]) or pd.api.types.is_datetime64_any_dtype(df[c])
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
        return spec.with_changes(x=d.x, ys=d.ys, color_by=None)

    def default_spec(self, keep: PlotSpec | None = None) -> PlotSpec:
        """First plottable column is X, the second is Y; other settings come from ``keep``.

        Text columns (such as the PPMS ``Comment``) are passed over, so the
        default plot is never empty. With one plottable column it is Y against
        the row number.
        """
        base = (keep or PlotSpec()).with_changes(
            x=None, ys=(), color_by=None, xlabel="", ylabel="", xlim=(None, None), ylim=(None, None)
        )
        cols = self.plottable_columns()
        if len(cols) >= 2:
            return base.with_changes(x=cols[0], ys=(cols[1],))
        if len(cols) == 1:
            return base.with_changes(x=None, ys=(cols[0],))
        return base

    def update_spec(self, **changes) -> PlotSpec:
        if "plot_type" in changes and changes["plot_type"] not in PLOT_TYPES:
            raise ValueError(f"Unknown plot type {changes['plot_type']!r}.")
        if "ys" in changes:
            changes["ys"] = tuple(changes["ys"])
        self.spec = self._keep_valid(self.spec.with_changes(**changes))
        return self.spec

    def _keep_valid(self, spec: PlotSpec) -> PlotSpec:
        cols = set(self.columns())
        return spec.with_changes(
            x=spec.x if spec.x in cols else None,
            ys=tuple(c for c in spec.ys if c in cols),
            color_by=spec.color_by if spec.color_by in cols else None,
        )

    def render(self, fig: Figure) -> RenderResult:
        if self.loaded is None:
            fig.clear()
            return RenderResult()
        return render(fig, self.loaded.data, self.spec, self.label, self.max_points)

    # ------------------------------------------------------------ status

    def describe(self) -> str:
        """One line for the status bar / file label."""
        if self.loaded is None or self.path is None:
            return "No file open."
        df = self.loaded.data
        hidden = len(df.columns) - len(self.columns())
        text = f"{self.path.name}: {len(df):,} rows, {len(self.columns())} columns"
        if hidden:
            text += f" ({hidden} empty hidden)"
        if self.preset_name:
            text += f", preset {self.preset_name!r}"
        return text
