"""The GUI's logic, without Qt: what files are open, how they were imported, what to plot.

A plot shows one or more *datasets* (:class:`Dataset`): a file with its import
settings, hidden columns, column mapping, display settings (label, colour, line,
marker, Y axis) and its own formula and fit. :class:`PlotController` holds the
ordered list of datasets, the settings shared by the whole plot (plot type, axes,
title, grid, legend) and which dataset is *active*. The tabs and the table work on
the active dataset: every attribute and method of the active dataset can be used
on the controller directly (``ctl.loaded``, ``ctl.update_spec(...)``), so with one
file it behaves as it did before several files were possible.

The windows only translate widget changes into calls on the controller and show
what it returns, so everything here is tested without a window.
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
    NO_X_TYPES,
    PLOT_TYPES,
    XYZ_TYPES,
    Layer,
    PlotSpec,
    RenderResult,
    render_layers,
)

PREVIEW_ROWS = 100


class XKindError(LoadError):
    """A file cannot join the plot: its X would be dates where the plot has numbers
    (or the other way round). The import dialog cannot help with this."""


@dataclass
class OpenResult:
    """What happened when a file was opened, for the status bar."""

    path: Path
    preset: str | None = None  # name of the preset that was applied
    warnings: list[str] = field(default_factory=list)  # from reading the file
    notes: list[str] = field(default_factory=list)  # what PlotLab chose, for the status bar


# A fixed, colour-blind-safe cycle (Okabe & Ito) for several datasets in one plot.
COLOR_CYCLE = (
    "#0072B2",  # blue
    "#E69F00",  # orange
    "#009E73",  # green
    "#D55E00",  # vermillion
    "#CC79A7",  # purple
    "#56B4E9",  # sky blue
    "#000000",  # black
    "#F0E442",  # yellow
)
LINESTYLES = {"solid": "-", "dashed": "--", "dotted": ":", "dash-dot": "-."}
MARKERS = {
    "(plot type)": "",
    "circle": "o",
    "square": "s",
    "triangle": "^",
    "diamond": "D",
    "cross": "x",
    "plus": "+",
    "point": ".",
}
Y_AXES = ("left", "right")
MAX_DATASETS = 20
MAX_LABEL = 200
_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


class Dataset:
    """One file in the plot: data, import settings, mapping, display, formula and fit.

    ``spec`` is the plot's shared settings (from the owning controller) with this
    dataset's column mapping; setting it stores the mapping here and the rest in
    the controller.
    """

    def __init__(self, owner: PlotController) -> None:
        self.owner = owner
        self.presets = owner.presets
        self.path: Path | None = None
        self.loaded: LoadedData | None = None
        self.options: ImportOptions | None = None  # text files only
        self.detected: ImportOptions | None = None
        self.report: DetectionReport | None = None
        self.preset_name: str | None = None
        self.hidden: tuple[str, ...] = ()  # columns the user chose to hide
        self.show_empty = False  # show hidden and empty columns
        self._mapping = {k: getattr(PlotSpec(), k) for k in MAPPING_FIELDS}
        # display
        self.name = ""  # legend label; "" -> the file name
        self.color: str | None = None  # None -> automatic
        self.linestyle = "-"
        self.marker = ""  # "" -> what the plot type uses
        self.visible = True
        self.y_axis = "left"
        # set when X was switched to match the plot's X kind: (column, note)
        self.x_switch: tuple[str, str] | None = None
        from plotlab.gui.formula_controller import FormulaController

        self.formula = FormulaController(self)
        from plotlab.gui.fit_controller import FitController

        self.fit = FitController(self)

    # ------------------------------------------------------------ spec and display

    @property
    def spec(self) -> PlotSpec:
        return self.owner._globals.with_changes(**self._mapping)

    @spec.setter
    def spec(self, spec: PlotSpec) -> None:
        self._mapping = {k: getattr(spec, k) for k in MAPPING_FIELDS}
        self.owner._globals = spec

    @property
    def label_text(self) -> str:
        """The dataset's name in the legend and the Datasets list."""
        if self.name:
            return self.name
        return self.path.name if self.path is not None else "(no file)"

    def set_display(self, **changes) -> None:
        """Change label (``name``), ``color``, ``linestyle``, ``marker``, ``visible``,
        ``y_axis``. Checks everything first; raises ValueError for values it cannot use."""
        checked = {}
        for key, value in changes.items():
            if key == "name":
                value = str(value).strip()
                if len(value) > MAX_LABEL:
                    raise ValueError(f"A label has at most {MAX_LABEL} characters.")
            elif key == "color":
                if value is not None and not _HEX_COLOR.match(str(value)):
                    raise ValueError(f"Not a colour: {value!r} (use #rrggbb).")
            elif key == "linestyle":
                if value not in LINESTYLES.values():
                    raise ValueError(f"Unknown line style {value!r}.")
            elif key == "marker":
                if value not in MARKERS.values():
                    raise ValueError(f"Unknown marker {value!r}.")
            elif key == "y_axis":
                if value not in Y_AXES:
                    raise ValueError("The Y axis is 'left' or 'right'.")
            elif key == "visible":
                value = bool(value)
            else:
                raise ValueError(f"Unknown display setting {key!r}.")
            checked[key] = value
        for key, value in checked.items():
            setattr(self, key, value)

    def x_kind(self) -> str | None:
        """What is on X: "number" (also the row number), "date" or "text"; None: no file."""
        if self.loaded is None:
            return None
        return column_kind(self.loaded.data, self.spec.x)

    # ------------------------------------------------------------ files

    @property
    def is_text(self) -> bool:
        return self.path is not None and _is_text_format(self.path)

    def open(
        self,
        path: str | Path,
        options: ImportOptions | None = None,
        hidden: tuple[str, ...] | None = None,
        new_plot: bool = True,
    ) -> OpenResult:
        """Load a file. On error the previous file stays open and LoadError is raised.

        ``options`` / ``hidden`` (from a session) replace the preset and detection.
        ``new_plot``: the plot's shared settings (labels, limits, title) start afresh;
        otherwise (a file added to a plot) only this dataset's mapping is set.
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
        old = self.spec
        if new_plot:
            # a new file: new mapping and labels; plot type, grid and legend stay
            self.spec = self.default_spec(
                PlotSpec(
                    plot_type=old.plot_type,
                    grid=old.grid,
                    legend=old.legend,
                    legend_loc=old.legend_loc,
                )
            )
        else:
            mapping = self.default_spec(old)
            self._mapping = {k: getattr(mapping, k) for k in MAPPING_FIELDS}
        if preset and preset.remember and preset.mapping:
            self.spec = self._with_mapping(self.spec, preset.mapping)
        return OpenResult(path, self.preset_name, list(loaded.meta.warnings))

    def prepare(self, path: str | Path) -> None:
        """Set up a file for the import dialog without reading it: path, detection,
        and the options of a matching preset (or the detected ones). Never raises
        for a file whose table cannot be found: the dialog is where to fix that."""
        path = Path(path)
        if not _is_text_format(path):
            raise LoadError(f"{path.name} is not a text file; it has no import options.")
        if not path.is_file():
            raise LoadError(f"{path.name} was not found.")
        preset = self.presets.match(path) if self.presets is not None else None
        try:
            self.detected, self.report = detect_options(path)
        except LoadError:
            self.detected, self.report = None, None
        self.path, self.loaded = path, None
        self.options = preset.options if preset else self.detected
        self.preset_name = preset.name if preset else None
        self.hidden = preset.hidden_columns if preset else ()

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

    def overlays(self) -> tuple[list, object, list[str]]:
        """The formula and fit curves and the fit residuals of this dataset."""
        overlays, problems = [], []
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
        return overlays, residuals, problems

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

    def pick_x_of_kind(self, kind: str) -> str | None:
        """Make X a column of ``kind`` ("number" or "date"); returns a note, or raises
        LoadError if the file has no such column."""
        cols = self.columns()
        df = self.loaded.data
        if kind == "date":
            dates = [c for c in cols if column_kind(df, c) == "date"]
            if not dates:
                raise LoadError("it has no date column")
            self._mapping["x"] = dates[0]
        else:
            numbers = [c for c in cols if column_kind(df, c) == "number"]
            x, ys = default_mapping(self.loaded, numbers)
            if x is None:
                raise LoadError("it has no second number column to use as X")
            self._mapping["x"] = x
            if ys and not [y for y in self._mapping["ys"] if y != x]:
                self._mapping["ys"] = ys
            self._mapping["ys"] = tuple(y for y in self._mapping["ys"] if y != x)
        return (
            f"X of {self.label_text} switched to {self.label(self._mapping['x'])!r} "
            f"to match the {kind}s on the plot's X axis."
        )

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


# ---------------------------------------------------------------- several datasets

# Used on the controller as on the active dataset (see the module docstring).
_DELEGATED_STATE = (
    "path",
    "loaded",
    "options",
    "detected",
    "report",
    "preset_name",
    "hidden",
    "show_empty",
    "spec",
    "formula",
    "fit",
)
_DELEGATED_METHODS = frozenset(
    {
        "is_text",
        "preview",
        "apply_options",
        "preset_list",
        "active_preset",
        "save_preset",
        "remember",
        "forget",
        "mapping",
        "delete_preset",
        "default_pattern",
        "columns",
        "plottable_columns",
        "numeric_columns",
        "label",
        "set_show_empty",
        "preview_table",
        "default_spec",
        "update_spec",
        "effective_spec",
        "x_kind",
        "_keep_valid",
        "_mapping_only",
        "_default_z",
        "_with_mapping",
        "_store_mapping",
    }
)


def _delegate(name: str) -> property:
    def get(self):
        return getattr(self.active, name)

    def set_(self, value):
        setattr(self.active, name, value)

    return property(get, set_, doc=f"``{name}`` of the active dataset.")


class PlotController:
    """The datasets of one plot, the shared plot settings and the active dataset."""

    def __init__(
        self, presets: PresetStore | None = None, max_points: int = MAX_DISPLAY_POINTS
    ) -> None:
        self.presets = presets
        self.max_points = max_points
        self._globals = PlotSpec()
        self.datasets: list[Dataset] = [Dataset(self)]
        self._active = 0

    def __getattr__(self, name: str):
        if name in _DELEGATED_METHODS:
            return getattr(self.active, name)
        raise AttributeError(f"{type(self).__name__!r} object has no attribute {name!r}")

    # ------------------------------------------------------------ datasets

    @property
    def active(self) -> Dataset:
        return self.datasets[self._active]

    @property
    def active_index(self) -> int:
        return self._active

    @property
    def loaded_datasets(self) -> list[Dataset]:
        return [d for d in self.datasets if d.loaded is not None]

    def visible_datasets(self) -> list[Dataset]:
        return [d for d in self.datasets if d.loaded is not None and d.visible]

    def open(
        self,
        path: str | Path,
        options: ImportOptions | None = None,
        hidden: tuple[str, ...] | None = None,
    ) -> OpenResult:
        """Open one file as a new plot (as before several files were possible).

        The active dataset reads the file (its formula stays, as before); the other
        datasets are removed. On error nothing changes and LoadError is raised.
        """
        ds = self.active
        result = ds.open(path, options, hidden)
        ds.name, ds.color, ds.visible, ds.y_axis = "", None, True, "left"
        ds.linestyle, ds.marker = "-", ""
        self.datasets, self._active = [ds], 0
        return result

    def add_file(
        self,
        path: str | Path,
        options: ImportOptions | None = None,
        hidden: tuple[str, ...] | None = None,
    ) -> OpenResult:
        """Add a file to the plot as a new dataset, which becomes the active one.

        Presets and detection work as for :meth:`open`. If the file's X is of another
        kind (numbers vs dates) than the plot's, another X of the right kind is taken
        or the file is refused (LoadError). The first file of an empty plot is opened.
        """
        if not self.loaded_datasets:
            return self.open(path, options, hidden)
        if len(self.datasets) >= MAX_DATASETS:
            raise LoadError(f"A plot has at most {MAX_DATASETS} files.")
        ds = Dataset(self)
        result = ds.open(path, options, hidden, new_plot=False)
        wanted = self.plot_x_kind()
        have = ds.x_kind()
        if wanted is not None and have != wanted and self.spec.plot_type not in NO_X_TYPES:
            try:
                note = ds.pick_x_of_kind(wanted)
                ds.x_switch = (ds._mapping["x"], note)
                result.notes.append(note)
            except LoadError as e:
                raise XKindError(
                    f"{Path(path).name} cannot be added: the plot has {wanted}s on X and "
                    f"{e}. Numbers and dates cannot share one X axis."
                ) from None
        ds.color = self.free_color()
        self.datasets.append(ds)
        self._active = len(self.datasets) - 1
        return result

    def prepare_file(self, path: str | Path) -> Dataset:
        """A dataset for the import dialog of a file that is not in the plot yet."""
        ds = Dataset(self)
        ds.prepare(path)
        return ds

    def dataset_notes(self) -> list[str]:
        """Notes on what PlotLab chose for the visible datasets (X switched to match)."""
        return [
            ds.x_switch[1]
            for ds in self.visible_datasets()
            if ds.x_switch is not None and ds.spec.x == ds.x_switch[0]
        ]

    def add_dataset(self, ds: Dataset) -> None:
        """Append an already loaded dataset (sessions); no checks."""
        if len(self.datasets) >= MAX_DATASETS:
            raise LoadError(f"A plot has at most {MAX_DATASETS} files.")
        if not self.loaded_datasets:
            self.datasets = []
        self.datasets.append(ds)

    def clear(self) -> None:
        """No file at all (a new, empty plot); the shared settings stay."""
        self.datasets, self._active = [Dataset(self)], 0

    def remove_dataset(self, index: int) -> None:
        self._check_index(index)
        if len(self.datasets) == 1:
            self.clear()
            return
        del self.datasets[index]
        if self._active > index or self._active >= len(self.datasets):
            self._active = max(0, self._active - 1)

    def move_dataset(self, index: int, delta: int) -> int:
        """Move a dataset up (-1) or down (+1); returns its new place."""
        self._check_index(index)
        new = min(max(index + delta, 0), len(self.datasets) - 1)
        active = self.active
        ds = self.datasets.pop(index)
        self.datasets.insert(new, ds)
        self._active = self.datasets.index(active)
        return new

    def set_active(self, index: int) -> None:
        self._check_index(index)
        self._active = index

    def set_display(self, index: int, **changes) -> None:
        """Change label (``name``), ``color``, ``linestyle``, ``marker``, ``visible``,
        ``y_axis`` of a dataset. Raises ValueError for values it cannot use."""
        self._check_index(index)
        self.datasets[index].set_display(**changes)

    def _check_index(self, index: int) -> None:
        if not 0 <= index < len(self.datasets):
            raise IndexError(f"No dataset {index}.")

    def free_color(self) -> str:
        used = {self.color_of(d) for d in self.loaded_datasets}
        for c in COLOR_CYCLE:
            if c not in used:
                return c
        return COLOR_CYCLE[len(self.datasets) % len(COLOR_CYCLE)]

    def color_of(self, ds: Dataset) -> str:
        """The colour a dataset is drawn with when the plot has several."""
        if ds.color:
            return ds.color
        i = self.datasets.index(ds) if ds in self.datasets else 0
        return COLOR_CYCLE[i % len(COLOR_CYCLE)]

    def plot_x_kind(self) -> str | None:
        """The kind of X of the plot: the active dataset's, if it is shown."""
        shown = self.visible_datasets()
        ref = self.active if self.active in shown else (shown[0] if shown else None)
        return ref.x_kind() if ref is not None else None

    # ------------------------------------------------------------ drawing

    def render(self, fig: Figure) -> RenderResult:
        if self.active.loaded is None:
            fig.clear()
            return RenderResult()
        spec = self.effective_spec()
        shown = self.visible_datasets()
        warnings: list[str] = []
        if spec.plot_type in XYZ_TYPES and len(shown) > 1:
            if self.active in shown:
                warnings.append(
                    f"A {spec.plot_type} shows one dataset: the active one "
                    f"({self.active.label_text})."
                )
                shown = [self.active]
            else:
                shown = shown[:1]
        if not shown:
            fig.clear()
            ax = fig.add_subplot(111)
            ax.text(0.5, 0.5, "No dataset is visible", ha="center", va="center")
            ax.set_axis_off()
            return RenderResult(warnings=["Every dataset is hidden (Datasets list)."])
        multi = len(shown) > 1
        kind = self.plot_x_kind()
        layers = []
        for ds in shown:
            if multi and kind and spec.plot_type not in NO_X_TYPES and ds.x_kind() != kind:
                warnings.append(
                    f"{ds.label_text} is not drawn: its X has {ds.x_kind()}s, the plot "
                    f"{kind}s. Numbers and dates cannot share one X axis."
                )
                continue
            overlays, residuals = [], None
            color = self.color_of(ds) if multi or ds.color else None
            if ds is self.active:
                overlays, residuals, problems = ds.overlays()
                warnings += problems
                # formula, fit and residuals in the dataset's colour (C0: the first
                # colour, which a single dataset without its own colour is drawn in)
                for ov in [*overlays, residuals]:
                    if ov is not None and ov.color is None:
                        ov.color = color or "C0"
            ds_spec = ds.effective_spec()
            layers.append(
                Layer(
                    ds.loaded.data,
                    ds_spec,
                    ds.label,
                    name=ds.label_text,
                    color=color,
                    linestyle=ds.linestyle if ds.linestyle != "-" else None,
                    marker=ds.marker or None,
                    right=ds.y_axis == "right",
                    overlays=overlays,
                    residuals=residuals,
                )
            )
        result = render_layers(fig, layers, spec, self.max_points)
        result.warnings += warnings
        result.notes = self.dataset_notes() + result.notes
        return result

    def describe(self) -> str:
        text = self.active.describe()
        n = len(self.loaded_datasets)
        if n > 1:
            text += f"; {n} files in the plot"
        return text


for _name in _DELEGATED_STATE:
    setattr(PlotController, _name, _delegate(_name))
del _name


def column_kind(df: pd.DataFrame, column: str | None) -> str:
    """ "number", "date" or "text" (a column of words: bar categories)."""
    if column is None:
        return "number"  # the row number
    s = df[column]
    if pd.api.types.is_datetime64_any_dtype(s):
        return "date"
    if pd.api.types.is_numeric_dtype(s):
        return "number"
    return "text"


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
