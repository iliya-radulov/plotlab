"""Main window: controls on the left, plot (with toolbar) and data preview on the right.

Every control change goes to the :class:`PlotController` and the plot is redrawn
shortly after. Errors are shown in the window; they never close it.
"""

from __future__ import annotations

import html
import logging
import math
import traceback
from pathlib import Path

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.figure import Figure
from PySide6.QtCore import QStandardPaths, Qt, QTimer
from PySide6.QtGui import QAction, QIcon, QKeySequence
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QStyle,
    QTableView,
    QTabWidget,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from plotlab import export as ex
from plotlab import session as sess
from plotlab.gui.controller import MAX_DATASETS, PREVIEW_ROWS, PlotController, XKindError
from plotlab.gui.datasets_panel import DatasetsPanel
from plotlab.gui.export_dialogs import CsvExportDialog, FigureExportDialog
from plotlab.gui.fit_panel import FitPanel
from plotlab.gui.formula_panel import FormulaPanel
from plotlab.gui.import_dialog import ImportDialog, header_labels
from plotlab.gui.settings import AppSettings
from plotlab.gui.table_model import DataFrameModel
from plotlab.loaders import ImportOptions, LoadError, PresetStore, is_text_format
from plotlab.plotting import (
    DOWNSAMPLED_TYPES,
    ERRORBAR_TYPES,
    LEGEND_LOCATIONS,
    PLOT_TYPES,
    XYZ_TYPES,
)

log = logging.getLogger(__name__)
ROW_NUMBER = "(row number)"
NONE = "(none)"
DATA_PATTERNS = "*.csv *.CSV *.tsv *.txt *.dat *.xy *.parquet *.pq"
FILE_FILTER = f"Data files ({DATA_PATTERNS});;All files (*)"
OPEN_FILTER = (
    f"Data files and sessions ({DATA_PATTERNS} *{sess.SUFFIX});;Data files ({DATA_PATTERNS});;"
    f"PlotLab sessions (*{sess.SUFFIX});;All files (*)"
)

HELP_TITLE = "How to use PlotLab"
HELP_LINES = (
    "<b>Open</b> a data file (Open…, File menu, or drag it onto the window); "
    "<b>Import settings…</b> shows what was detected and lets you change it.",
    "<b>Columns</b>: choose X and tick one or more Y columns (also colour, Z, error bars).",
    "<b>Plot type</b>: line, scatter, line+markers, histogram, bar, heatmap, contour; "
    "the <b>Axes</b> box sets labels, log scales, limits, grid, title and legend.",
    "<b>Formula</b> tab: type LaTeX such as <code>y = A \\sin(\\omega x)</code>; extra "
    "symbols become parameters with sliders; add the result as a column.",
    "<b>Fit</b> tab: fit the formula's parameters to the data (range by X or by rows).",
    "<b>Datasets</b>: Add file… puts more files in the same plot; tick to show, select "
    "to edit one; each has its own import settings, columns, formula and fit.",
    "<b>Sessions</b>: Save session keeps everything except the data itself; Open session "
    "(or drop a *.plotlab.json) brings it back. * in the title = unsaved changes.",
    "<b>Export…</b>: the plot as PNG, PDF or SVG; the plotted data as CSV; the fit report.",
    "Zoom and pan with the toolbar above the plot; the house button goes back.",
    "Settings and import presets are remembered between runs (File > Reset settings…).",
)


def is_session_file(path: str | Path) -> bool:
    return str(path).lower().endswith(sess.SUFFIX)


def _dialog_can_help(path: Path) -> bool:
    """A text file the import dialog may be able to read (not empty, not binary)."""
    try:
        with open(path, "rb") as f:
            head = f.read(8192)
    except OSError:
        return False
    return bool(head.strip()) and b"\x00" not in head


def default_preset_store() -> PresetStore:
    folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppConfigLocation)
    return PresetStore(Path(folder or Path.home() / ".plotlab") / "import_presets.json")


class MainWindow(QMainWindow):
    def __init__(
        self, controller: PlotController | None = None, settings: AppSettings | None = None
    ):
        super().__init__()
        self.ctl = controller or PlotController(default_preset_store())
        self.settings = settings or AppSettings()
        self.session_path: Path | None = None
        self._baseline: str | None = None  # state when last saved / loaded / opened
        self.setWindowTitle("PlotLab")
        self.resize(1300, 850)
        self.setAcceptDrops(True)
        self._updating = False
        self.last_result = None

        self._replot_timer = QTimer(self, singleShot=True, interval=80)
        self._replot_timer.timeout.connect(self.replot)
        self._build()
        self._build_menu()
        self._restore_layout()
        self._refresh_controls()
        self.statusBar().showMessage("Open a file (button or drag and drop).")

    # ------------------------------------------------------------ layout

    def _build(self) -> None:
        # file
        self.open_btn = QPushButton("Open…")
        self.open_btn.setToolTip("Open a data file (or a session) as a new plot")
        self.import_btn = QPushButton("Import settings…")
        self.open_session_btn = QPushButton("Open session…")
        self.save_session_btn = QPushButton("Save session")
        self.save_session_btn.setToolTip("Save to the current session file (asks the first time)")
        self.save_session_as_btn = QPushButton("Save session as…")
        self.export_btn = QToolButton(text="Export…")
        self.export_btn.setToolTip("Export the plot, the plotted data or the fit report")
        self.export_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.export_btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.file_label = QLabel("No file open.", wordWrap=True)
        self.show_empty = QCheckBox("Show hidden and empty columns")
        file_box = QGroupBox("File")
        fl = QVBoxLayout(file_box)
        row = QHBoxLayout()
        row.addWidget(self.open_btn)
        row.addWidget(self.import_btn)
        fl.addLayout(row)
        srow = QGridLayout()
        srow.addWidget(self.open_session_btn, 0, 0)
        srow.addWidget(self.save_session_btn, 0, 1)
        srow.addWidget(self.save_session_as_btn, 1, 0)
        srow.addWidget(self.export_btn, 1, 1)
        fl.addLayout(srow)
        fl.addWidget(self.file_label)
        fl.addWidget(self.show_empty)

        # mapping
        self.plot_type = QComboBox()
        self.plot_type.addItems(list(PLOT_TYPES))
        self.x_combo = QComboBox()
        self.y_list = QListWidget()
        self.y_list.setMinimumHeight(160)
        self.color_combo = QComboBox()
        self.z_combo = QComboBox()
        self.levels = QSpinBox(minimum=2, maximum=200, value=10)
        self.xerr_combo = QComboBox()
        self.yerr_combo = QComboBox()
        self.y_hint = QLabel("Y (tick one or more)")
        map_box = QGroupBox("Columns")
        ml = QFormLayout(map_box)
        ml.addRow("Plot type", self.plot_type)
        ml.addRow("X", self.x_combo)
        ml.addRow(self.y_hint)
        ml.addRow(self.y_list)
        ml.addRow("Color by", self.color_combo)
        ml.addRow("Z", self.z_combo)
        ml.addRow("Contour levels", self.levels)
        ml.addRow("X error", self.xerr_combo)
        ml.addRow("Y error", self.yerr_combo)

        # axes
        self.title_edit = QLineEdit()
        self.xlabel_edit = QLineEdit(placeholderText="auto (column and unit)")
        self.ylabel_edit = QLineEdit(placeholderText="auto")
        self.xlog = QCheckBox("log")
        self.ylog = QCheckBox("log")
        self.xmin, self.xmax, self.ymin, self.ymax = (
            QLineEdit(placeholderText="auto") for _ in range(4)
        )
        self.grid = QCheckBox("Grid")
        self.legend = QCheckBox("Legend")
        self.legend_loc = QComboBox()
        self.legend_loc.addItems(list(LEGEND_LOCATIONS))
        axes_box = QGroupBox("Axes")
        al = QFormLayout(axes_box)
        al.addRow("Title", self.title_edit)
        al.addRow("X label", self.xlabel_edit)
        al.addRow("Y label", self.ylabel_edit)
        al.addRow("X scale", self.xlog)
        al.addRow("Y scale", self.ylog)
        al.addRow("X min / max", _pair(self.xmin, self.xmax))
        al.addRow("Y min / max", _pair(self.ymin, self.ymax))
        al.addRow(_pair(self.grid, self.legend))
        al.addRow("Legend position", self.legend_loc)

        self.messages = QLabel(wordWrap=True)
        self.messages.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        self.datasets_panel = DatasetsPanel(
            self.ctl,
            self._on_active_changed,
            self._on_datasets_changed,
            self.ask_add_files,
            self.open_import_dialog_for,
        )

        left = QWidget()
        ll = QVBoxLayout(left)
        for w in (file_box, self.datasets_panel, map_box, axes_box, self.messages):
            ll.addWidget(w)
        ll.addStretch()
        self.formula_panel = FormulaPanel(
            self.ctl.formula, self.schedule_replot, self._on_formula_columns
        )
        self.tabs = QTabWidget()
        self.tabs.addTab(_scrolled(left), "Plot")
        self.tabs.addTab(_scrolled(self.formula_panel), "Formula")
        self.fit_panel = FitPanel(
            self.ctl.fit,
            self.schedule_replot,
            lambda: self.figure.axes[0].get_xlim() if self.figure.axes else (0.0, 1.0),
            self.formula_panel.refresh,
        )
        self.tabs.addTab(_scrolled(self.fit_panel), "Fit")
        self.tabs.currentChanged.connect(lambda _i: self.fit_panel.refresh())
        self.tabs.setMinimumWidth(420)

        # plot + preview
        self.figure = Figure(layout="constrained")
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.toolbar = NavigationToolbar2QT(self.canvas, self)
        plot_w = QWidget()
        pl = QVBoxLayout(plot_w)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.addWidget(self.toolbar)
        pl.addWidget(self.canvas)
        self.model = DataFrameModel()
        self.table = QTableView()
        self.table.setModel(self.model)
        self.right_splitter = right = QSplitter(Qt.Orientation.Vertical)
        right.addWidget(plot_w)
        right.addWidget(self.table)
        right.setSizes([600, 220])

        self.main_splitter = main = QSplitter()
        main.addWidget(self.tabs)
        main.addWidget(right)
        main.setStretchFactor(1, 1)
        main.setSizes([440, 960])
        self.setCentralWidget(main)

        # signals
        self.open_btn.clicked.connect(self.ask_open)
        self.import_btn.clicked.connect(self.open_import_dialog)
        self.open_session_btn.clicked.connect(self.ask_open_session)
        self.save_session_btn.clicked.connect(self.save_session)
        self.save_session_as_btn.clicked.connect(lambda: self.save_session_as())
        self.show_empty.toggled.connect(self._on_show_empty)
        self.plot_type.currentTextChanged.connect(self._on_mapping)
        self.x_combo.currentIndexChanged.connect(self._on_mapping)
        for w in (self.color_combo, self.z_combo, self.xerr_combo, self.yerr_combo):
            w.currentIndexChanged.connect(self._on_mapping)
        self.levels.valueChanged.connect(self._on_mapping)
        self.y_list.itemChanged.connect(self._on_mapping)
        for w in (self.title_edit, self.xlabel_edit, self.ylabel_edit):
            w.textChanged.connect(self._on_axes)
        for w in (self.xmin, self.xmax, self.ymin, self.ymax):
            w.textChanged.connect(self._on_axes)
        for w in (self.xlog, self.ylog, self.grid, self.legend):
            w.toggled.connect(self._on_axes)
        self.legend_loc.currentIndexChanged.connect(self._on_axes)

    # ------------------------------------------------------------ menu, title, layout

    def _build_menu(self) -> None:
        m = self.menuBar().addMenu("&File")

        def act(text, slot, shortcut=None, tip=None, menu=m):
            a = QAction(text, self)
            if shortcut:
                a.setShortcut(QKeySequence(shortcut))
            keys = a.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
            tip = tip or text.rstrip("…")
            a.setToolTip(f"{tip} ({keys})" if keys else tip)
            a.triggered.connect(lambda _checked=False: slot())
            menu.addAction(a)
            return a

        self.act_open = act(
            "Open data file…",
            self.ask_open,
            QKeySequence.StandardKey.Open,
            "Open a data file (or a session) as a new plot",
        )
        self.act_add = act(
            "Add file to plot…",
            self.ask_add_files,
            "Ctrl+Shift+A",
            "Add one or more files to the plot",
        )
        m.addSeparator()
        self.act_open_session = act("Open session…", self.ask_open_session, "Ctrl+Shift+O")
        self.act_save_session = act(
            "Save session",
            self.save_session,
            QKeySequence.StandardKey.Save,
            "Save the session (asks for a name the first time)",
        )
        self.act_save_session_as = act(
            "Save session as…", self.save_session_as, QKeySequence.StandardKey.SaveAs
        )
        m.addSeparator()
        self.act_export_plot = act(
            "Export plot…", self.ask_export_plot, "Ctrl+E", "Export the plot as PNG, PDF or SVG"
        )
        self.act_export_data = act(
            "Export data…", self.ask_export_data, None, "Export the plotted data as CSV"
        )
        self.act_export_fit = act("Export fit report…", self.ask_export_fit)
        m.addSeparator()
        self.act_reset = act("Reset settings…", self.ask_reset_settings)
        self.act_quit = act("Quit", self.close, QKeySequence.StandardKey.Quit, "Quit PlotLab")

        h = self.menuBar().addMenu("&Help")
        self.act_help = act(
            "How to use PlotLab", self.show_help, QKeySequence.StandardKey.HelpContents, menu=h
        )

        export_menu = QMenu(self)
        for a in (self.act_export_plot, self.act_export_data, self.act_export_fit):
            export_menu.addAction(a)
        self.export_btn.setMenu(export_menu)

        self.main_toolbar = tb = QToolBar("File", self)
        tb.setObjectName("file_toolbar")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        sp, ti = QStyle.StandardPixmap, QIcon.ThemeIcon
        for a, theme, fallback in (
            (self.act_open, ti.DocumentOpen, sp.SP_DialogOpenButton),
            (self.act_add, ti.ListAdd, sp.SP_FileDialogNewFolder),
            (self.act_open_session, ti.FolderOpen, sp.SP_DirOpenIcon),
            (self.act_save_session, ti.DocumentSave, sp.SP_DialogSaveButton),
            (self.act_save_session_as, ti.DocumentSaveAs, sp.SP_DialogSaveButton),
            (self.act_export_plot, ti.InsertImage, sp.SP_FileDialogContentsView),
            (self.act_export_data, ti.DocumentSend, sp.SP_FileDialogDetailedView),
            (self.act_export_fit, ti.DocumentProperties, sp.SP_FileDialogInfoView),
            (self.act_help, None, sp.SP_MessageBoxQuestion),
        ):
            # the desktop's icon theme (Linux), else Qt's own icons (macOS)
            own = self.style().standardIcon(fallback)
            a.setIcon(QIcon.fromTheme(theme, own) if theme is not None else own)
        for a in (self.act_open, self.act_add):
            tb.addAction(a)
        tb.addSeparator()
        for a in (self.act_open_session, self.act_save_session):
            tb.addAction(a)
        tb.addSeparator()
        for a in (self.act_export_plot, self.act_export_data):
            tb.addAction(a)
        tb.addSeparator()
        tb.addAction(self.act_help)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, tb)
        self.help_dialog: QDialog | None = None

    def show_help(self) -> QDialog:
        """A small, non-modal window with how to use PlotLab."""
        if self.help_dialog is None:
            dlg = QDialog(self)
            dlg.setWindowTitle(HELP_TITLE)
            text = QLabel("<ol>" + "".join(f"<li>{line}</li>" for line in HELP_LINES) + "</ol>")
            text.setWordWrap(True)
            text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            close = QPushButton("Close")
            close.clicked.connect(dlg.close)
            lay = QVBoxLayout(dlg)
            lay.addWidget(text)
            lay.addWidget(close, alignment=Qt.AlignmentFlag.AlignRight)
            dlg.resize(620, 420)
            self.help_dialog = dlg
        self.help_dialog.show()
        self.help_dialog.raise_()
        return self.help_dialog

    def _restore_layout(self) -> None:
        geometry = self.settings.get_bytes("window/geometry")
        if geometry is not None:
            self.restoreGeometry(geometry)
        for key, splitter in (
            ("window/main_splitter", self.main_splitter),
            ("window/right_splitter", self.right_splitter),
        ):
            state = self.settings.get_bytes(key)
            if state is not None:
                splitter.restoreState(state)

    def save_layout(self) -> None:
        self.settings.set_bytes("window/geometry", self.saveGeometry())
        self.settings.set_bytes("window/main_splitter", self.main_splitter.saveState())
        self.settings.set_bytes("window/right_splitter", self.right_splitter.saveState())
        self.settings.sync()

    def is_modified(self) -> bool:
        if self.ctl.loaded is None:
            return False
        return self._baseline != sess.fingerprint(self.ctl)

    def mark_saved(self) -> None:
        self._baseline = sess.fingerprint(self.ctl) if self.ctl.loaded is not None else None
        self.update_title()

    def update_title(self) -> None:
        if self.session_path is not None:
            name = self.session_path.name
        elif self.ctl.path is not None:
            name = self.ctl.path.name
        else:
            self.setWindowTitle("PlotLab")
            return
        self.setWindowTitle(f"PlotLab: {name}{'*' if self.is_modified() else ''}")

    def closeEvent(self, event) -> None:  # noqa: N802
        if not self.maybe_save():
            event.ignore()
            return
        self.save_layout()
        event.accept()

    def maybe_save(self) -> bool:
        """Before closing (or loading another session): True = go on."""
        if not self.is_modified():
            return True
        answer = self.ask_save_changes()
        if answer == "save":
            return self.save_session()
        return answer == "discard"

    def ask_save_changes(self) -> str:
        """ "save", "discard" or "cancel" (tests replace this)."""
        buttons = (
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel
        )
        answer = QMessageBox.question(
            self,
            "Unsaved changes",
            "The session has changes that are not saved. Save them?",
            buttons,
            QMessageBox.StandardButton.Save,
        )
        return {
            QMessageBox.StandardButton.Save: "save",
            QMessageBox.StandardButton.Discard: "discard",
        }.get(answer, "cancel")

    # ------------------------------------------------------------ sessions

    def ask_open_session(self) -> None:
        if not self.maybe_save():
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open session",
            self.settings.folder("session"),
            f"PlotLab sessions (*{sess.SUFFIX});;All files (*)",
        )
        if path:
            self.open_session(path)

    def open_session(self, path: str | Path) -> bool:
        """Open a session; every problem ends in an error message, never in a crash."""
        try:
            return self._open_session(Path(path))
        except Exception as e:  # noqa: BLE001 - a bad session must not close the window
            log.exception("Opening the session %s failed", path)
            self.show_error("Cannot open the session", f"Unexpected problem: {e}")
            try:
                self._show_controller_state()
            except Exception:  # noqa: BLE001
                log.exception("Could not show the state after a failed session load")
            return False

    def _open_session(self, path: Path) -> bool:
        try:
            state = sess.read_session(path)
        except sess.SessionError as e:
            self.show_error("Cannot open the session", str(e))
            return False
        self.settings.set_folder("session", path.resolve().parent)
        data_paths: list[Path | None] = []
        for dstate in state["datasets"]:
            data = sess.find_data_file(dstate, path)
            if data is None:
                expected = sess.data_candidates(dstate, path)
                where = "\n".join(str(p) for p in expected) or "(no data file in the session)"
                data = self.ask_for_missing_data(
                    f"The data file of {sess.dataset_name(dstate)!r} was not found. "
                    f"It was looked for at:\n{where}\n\nPlease choose the data file"
                    + (", or cancel to leave it out." if len(state["datasets"]) > 1 else "."),
                    expected[0].name if expected else "",
                )
            data_paths.append(data)
        if not any(data_paths):
            self.statusBar().showMessage("Session not opened: no data file.", 8000)
            return False
        try:
            restored = sess.apply_session(self.ctl, state, data_paths)
        except sess.SessionError as e:
            self.show_error("Cannot open the session", str(e))
            return False
        except LoadError as e:
            self.show_error("Cannot open the data file of the session", str(e))
            self._show_controller_state()
            return False
        self.session_path = path
        self.settings.set_folder("data", restored.data_path.resolve().parent)
        self._show_controller_state()
        self.mark_saved()
        if restored.warnings:
            self._set_messages(list(self.ctl.loaded.meta.warnings) + restored.warnings)
            self.show_warning(
                "Session opened with changes",
                "The session was opened, but not everything could be restored:\n\n"
                + "\n".join(f"• {w}" for w in restored.warnings),
            )
        self.statusBar().showMessage(f"Session {path.name} opened.", 8000)
        return True

    def _show_controller_state(self) -> None:
        """Bring all controls in line with the controller (after a session load)."""
        self._bind_panels()
        self.show_empty.blockSignals(True)
        self.show_empty.setChecked(self.ctl.show_empty)
        self.show_empty.blockSignals(False)
        self._refresh_controls()
        self.formula_panel.load_state()
        self.fit_panel.refresh()
        self.replot()

    def ask_for_missing_data(self, message: str, name: str) -> Path | None:
        """Tell the user the data file is missing and let them choose it (tests replace this)."""
        QMessageBox.information(self, "Data file not found", message)
        path, _ = QFileDialog.getOpenFileName(
            self,
            f"Locate the missing data file ({name})",
            self.settings.folder("data"),
            FILE_FILTER,
        )
        return Path(path) if path else None

    def save_session(self) -> bool:
        if self.session_path is None:
            return self.save_session_as()
        return self.write_session(self.session_path)

    def save_session_as(self, path: str | Path | None = None) -> bool:
        if self.ctl.loaded is None:
            self.statusBar().showMessage("Open a data file first.", 6000)
            return False
        if path is None:
            stem = self.ctl.path.name.split(".")[0]
            path, _ = QFileDialog.getSaveFileName(
                self,
                "Save session as",
                str(Path(self.settings.folder("session")) / f"{stem}{sess.SUFFIX}"),
                f"PlotLab sessions (*{sess.SUFFIX})",
            )
            if not path:
                return False
        return self.write_session(Path(path))

    def write_session(self, path: Path) -> bool:
        try:
            written = sess.save_session(self.ctl, path)
        except (OSError, ValueError) as e:
            self.show_error("Cannot save the session", str(e))
            return False
        self.session_path = written
        self.settings.set_folder("session", written.resolve().parent)
        self.mark_saved()
        self.statusBar().showMessage(f"Session saved: {written}", 8000)
        return True

    # ------------------------------------------------------------ export

    def current_view(self):
        return [(ax.get_xlim(), ax.get_ylim()) for ax in self.figure.axes]

    def figure_options(self) -> tuple[ex.FigureOptions, str]:
        d = self.settings.get_json("export/figure")
        try:
            options = ex.FigureOptions.from_dict(d)
            options.check()
        except (TypeError, ValueError, ex.ExportError):
            options = ex.FigureOptions()
        return options, d.get("format", "png")

    def ask_export_plot(self) -> None:
        if self.ctl.loaded is None:
            self.statusBar().showMessage("Open a data file first.", 6000)
            return
        options, fmt = self.figure_options()
        dlg = FigureExportDialog(options, fmt, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        options, fmt = dlg.options(), dlg.fmt()
        self.settings.set_json("export/figure", {**options.to_dict(), "format": fmt})
        stem = self.ctl.path.name.split(".")[0]
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export plot: choose the file",
            str(Path(self.settings.folder("export")) / f"{stem}.{fmt}"),
            f"{fmt.upper()} (*.{fmt})",
        )
        if path:
            if not path.lower().endswith(f".{fmt}"):
                path += f".{fmt}"
            self.export_plot(path, options)

    def export_plot(self, path: str | Path, options: ex.FigureOptions | None = None) -> bool:
        try:
            out = ex.export_figure(self.ctl, path, options, view=self.current_view())
        except (ex.ExportError, OSError, ValueError) as e:
            self.show_error("Cannot export the plot", str(e))
            return False
        self.settings.set_folder("export", Path(out).resolve().parent)
        self.statusBar().showMessage(f"Plot exported: {out}", 8000)
        return True

    def csv_options(self) -> ex.CsvOptions:
        try:
            options = ex.CsvOptions.from_dict(self.settings.get_json("export/csv"))
            options.check()
        except (TypeError, ValueError, ex.ExportError):
            options = ex.CsvOptions()
        return options

    def ask_export_data(self) -> None:
        if self.ctl.loaded is None:
            self.statusBar().showMessage("Open a data file first.", 6000)
            return
        several = len(self.ctl.visible_datasets()) > 1
        dlg = CsvExportDialog(self.csv_options(), self, several=several)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        options = dlg.options()
        self.settings.set_json("export/csv", options.to_dict())
        if several and options.datasets == "each":
            folder = QFileDialog.getExistingDirectory(
                self,
                "Export plotted data: choose a folder (one file per dataset)",
                self.settings.folder("export"),
            )
            if folder:
                self.export_data(folder, options)
            return
        stem = "datasets" if several and options.datasets == "long" else None
        stem = stem or self.ctl.path.name.split(".")[0]
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export plotted data: choose the file",
            str(Path(self.settings.folder("export")) / f"{stem}_plotted.csv"),
            "CSV (*.csv);;Text (*.txt)",
        )
        if path:
            self.export_data(path, options)

    def export_data(self, path: str | Path, options: ex.CsvOptions | None = None) -> bool:
        try:
            written = ex.export_data(self.ctl, path, options)
        except (ex.ExportError, OSError, ValueError) as e:
            self.show_error("Cannot export the data", str(e))
            return False
        self.settings.set_folder("export", written[0].resolve().parent)
        names = ", ".join(p.name for p in written)
        self.statusBar().showMessage(f"Data exported: {names}", 8000)
        return True

    def ask_export_fit(self) -> None:
        if not any(d.fit.current_result() is not None for d in self.ctl.loaded_datasets):
            self.show_error("No fit to export", "Fit the formula in the Fit tab first.")
            return
        stem = self.ctl.path.name.split(".")[0]
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export fit report: choose the file",
            str(Path(self.settings.folder("export")) / f"{stem}_fit.txt"),
            "Text (*.txt);;CSV (*.csv)",
        )
        if path:
            self.export_fit(path)

    def export_fit(self, path: str | Path) -> bool:
        try:
            out = ex.export_fit_report(self.ctl, path)
        except (ex.ExportError, OSError) as e:
            self.show_error("Cannot export the fit report", str(e))
            return False
        self.settings.set_folder("export", Path(out).resolve().parent)
        self.statusBar().showMessage(f"Fit report exported: {out}", 8000)
        return True

    # ------------------------------------------------------------ settings

    def ask_reset_settings(self) -> None:
        answer = QMessageBox.question(
            self,
            "Reset settings",
            "Forget the remembered folders, export options and window layout?\n"
            "(Import presets and sessions are not touched.)",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.reset_settings()

    def reset_settings(self) -> None:
        self.settings.reset()
        self.resize(1300, 850)
        self.main_splitter.setSizes([440, 960])
        self.right_splitter.setSizes([600, 220])
        self.statusBar().showMessage("Settings reset.", 8000)

    def show_warning(self, title: str, text: str) -> None:
        """A non-fatal notice (tests replace this)."""
        QMessageBox.information(self, title, text)

    # ------------------------------------------------------------ files

    def ask_open(self) -> None:
        folder = self.settings.folder("data")
        path, _ = QFileDialog.getOpenFileName(
            self, "Open data file or session", folder, OPEN_FILTER
        )
        if path:
            self.open_path(path)

    def open_path(
        self,
        path: str | Path,
        options: ImportOptions | None = None,
        hidden: tuple[str, ...] | None = None,
    ) -> bool:
        """Open a data file as a new plot; a ``*.plotlab.json`` file opens as a session."""
        if is_session_file(path):
            return self.maybe_save() and self.open_session(path)
        try:
            result = self.ctl.open(path, options, hidden)
        except LoadError as e:
            self.show_error("Cannot open file", str(e))
            return False
        except Exception as e:  # noqa: BLE001 - never let a bad file close the window
            self.show_error(
                "Cannot open file", f"Unexpected error: {e}\n\n{traceback.format_exc()}"
            )
            return False
        self.settings.set_folder("data", Path(path).resolve().parent)
        self.session_path = None  # a new data file starts a new (unsaved) session
        self._after_load(result.warnings)
        self.mark_saved()
        if result.preset:
            self.statusBar().showMessage(f"Import preset {result.preset!r} applied.", 8000)
        return True

    def ask_add_files(self) -> None:
        folder = self.settings.folder("data")
        paths, _ = QFileDialog.getOpenFileNames(self, "Add files to the plot", folder, FILE_FILTER)
        if paths:
            self.add_paths(paths)

    def add_paths(self, paths) -> list[Path]:
        """Add files chosen together. One file: its import dialog opens (as for a first
        file). Several: presets and detection silently; the dialog opens only for a
        file that cannot be read as detected or that reads with warnings. Returns the
        files that were added; the status bar lists them."""
        paths = [Path(p) for p in paths]
        if len(paths) == 1:
            ok = self.add_path(paths[0], dialog="always")
            return paths if ok else []
        return self._add_several(paths)

    def _add_several(self, paths, added: list[Path] | None = None) -> list[Path]:
        paths = [Path(p) for p in paths]
        added = list(added or [])
        left_out: list[str] = []
        for i, p in enumerate(paths):
            if len(self.ctl.loaded_datasets) >= MAX_DATASETS:
                left_out += [q.name for q in paths[i:]]
                self.show_error(
                    "Cannot add more files", f"A plot has at most {MAX_DATASETS} files."
                )
                break
            if self.add_path(p, dialog="auto", report=False):
                added.append(p)
            else:
                left_out.append(p.name)
        self.statusBar().showMessage(_added_message(added, left_out, self.ctl), 15000)
        return added

    def add_path(self, path: str | Path, dialog: str = "auto", report: bool = True) -> bool:
        """Add one file to the plot as a new dataset, which becomes the active one
        (into an empty plot: the same as Open).

        ``dialog``: "always" opens the import dialog first (Cancel = not added);
        "auto" reads it with presets and detection and opens the dialog only if that
        fails or gives warnings; "never" does not open it.
        """
        path = Path(path)
        if is_session_file(path):
            self.show_error(
                "Cannot add a session to the plot",
                f"{path.name} is a session. Use Open session… to open it.",
            )
            return False
        text = is_text_format(path)
        if text and dialog == "always":
            return self._add_with_dialog(path)
        first = not self.ctl.loaded_datasets
        try:
            result = self._read_into_plot(path)
        except LoadError as e:
            can_help = text and not isinstance(e, XKindError) and _dialog_can_help(path)
            if dialog == "auto" and can_help:
                return self._add_with_dialog(path, problem=str(e), report=report)
            self.show_error("Cannot open file" if first else "Cannot add the file", str(e))
            return False
        except Exception as e:  # noqa: BLE001 - never let a bad file close the window
            log.exception("Adding %s failed", path)
            self.show_error("Cannot add the file", f"Unexpected problem: {e}")
            return False
        self._finish_add(path, result, first)
        if text and dialog == "auto" and result.warnings:
            self.open_import_dialog()  # Cancel keeps the file as it was read
        if report:
            self.statusBar().showMessage(_added_message([path], [], self.ctl), 15000)
        return True

    def _read_into_plot(self, path: Path, options=None, hidden=None):
        if not self.ctl.loaded_datasets:
            return self.ctl.open(path, options, hidden)
        return self.ctl.add_file(path, options, hidden)

    def _finish_add(self, path: Path, result, first: bool) -> None:
        self.settings.set_folder("data", path.resolve().parent)
        if first:
            self.session_path = None  # a new plot starts a new (unsaved) session
        self._after_load(result.warnings)
        if first:
            self.mark_saved()

    def _add_with_dialog(self, path: Path, problem: str | None = None, report=True) -> bool:
        """The import dialog for a file that is not in the plot yet; OK adds it."""
        try:
            ds = self.ctl.prepare_file(path)
        except LoadError as e:
            self.show_error("Cannot add the file", str(e))
            return False
        dlg = ImportDialog(ds, self)
        dlg.setWindowTitle(f"Import settings: {path.name} (add to the plot)")
        if problem:
            dlg.detected_label.setText(
                f"Could not be read with the detected settings:\n{problem}\n\n"
                + dlg.detected_label.text()
            )
        if not self.run_import_dialog(dlg):
            self.statusBar().showMessage(f"Not added: {path.name}.", 8000)
            return False
        first = not self.ctl.loaded_datasets
        try:
            result = self._read_into_plot(path, dlg.options(), dlg.hidden_columns())
        except LoadError as e:
            self.show_error("Cannot add the file", str(e))
            return False
        self._finish_add(path, result, first)
        self._remember_from(dlg)
        if first:
            self.mark_saved()
        if report:
            self.statusBar().showMessage(_added_message([path], [], self.ctl), 15000)
        return True

    def run_import_dialog(self, dlg: ImportDialog) -> bool:
        """Show the import dialog; True = OK (tests replace this)."""
        return dlg.exec() == QDialog.DialogCode.Accepted

    def open_import_dialog_for(self, index: int) -> None:
        """Import settings of any dataset (Datasets list): it becomes the active one."""
        self.ctl.set_active(index)
        self._on_active_changed()
        if not self.ctl.is_text:
            self.statusBar().showMessage(
                f"{self.ctl.active.label_text} has no import settings (not a text file).", 8000
            )
            return
        self.open_import_dialog()

    def _bind_panels(self) -> None:
        """The Formula and Fit tabs work on the active dataset."""
        self.formula_panel.fc = self.ctl.formula
        self.fit_panel.ft = self.ctl.fit

    def _on_active_changed(self) -> None:
        """Another dataset is active: the tabs and the table show it."""
        self._bind_panels()
        self._refresh_controls()
        self.formula_panel.load_state()
        self.fit_panel.refresh()
        self.schedule_replot()

    def _on_datasets_changed(self) -> None:
        self.schedule_replot()

    def open_import_dialog(self) -> None:
        if not self.ctl.is_text:
            return
        dlg = ImportDialog(self.ctl, self)
        if self.run_import_dialog(dlg):
            self.apply_import_dialog(dlg)

    def apply_import_dialog(self, dlg: ImportDialog) -> bool:
        """Use what the dialog shows: options, hidden columns, "Remember for this pattern"."""
        if not self.apply_import_options(dlg.options(), dlg.hidden_columns()):
            return False
        self._remember_from(dlg)
        self.file_label.setText(self.ctl.describe())
        return True

    def _remember_from(self, dlg: ImportDialog) -> None:
        """ "Remember for this pattern" of the dialog, for the active dataset."""
        try:
            if dlg.remember.isChecked():
                p = self.ctl.remember(dlg.remember_pattern.text())
                self.statusBar().showMessage(
                    f"Remembered for {p.pattern} (preset {p.name!r}).", 8000
                )
            else:
                self.ctl.forget()
        except (ValueError, OSError) as e:
            self.show_error("Could not save the preset", str(e))

    def apply_import_options(self, options, hidden=None) -> bool:
        try:
            result = self.ctl.apply_options(options, hidden)
        except LoadError as e:
            self.show_error("Cannot read the file with these settings", str(e))
            return False
        self._after_load(result.warnings)
        return True

    def _after_load(self, warnings: list[str]) -> None:
        self._bind_panels()
        self._refresh_controls()
        self.formula_panel.load_state()
        self.fit_panel.refresh()
        self._set_messages(warnings)
        self.replot()

    def show_error(self, title: str, text: str) -> None:
        self.statusBar().showMessage(f"{title}: {text.splitlines()[0]}", 15000)
        QMessageBox.warning(self, title, text)

    # drag and drop
    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if _local_files(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:  # noqa: N802
        files = _local_files(event.mimeData())
        if not files:
            event.ignore()
            return
        event.acceptProposedAction()
        sessions = [f for f in files if is_session_file(f)]
        if sessions:  # a session opens as a session; nothing else is dropped with it
            self.open_path(sessions[0])
            if len(files) > 1:
                self.statusBar().showMessage(
                    f"Opened the session {Path(sessions[0]).name}; the other files were not added.",
                    10000,
                )
            return
        if self.open_path(files[0]) and len(files) > 1:  # several files: all in one plot
            self._add_several(files[1:], added=[Path(files[0])])

    # ------------------------------------------------------------ controls <-> controller

    def _refresh_controls(self) -> None:
        """Fill every control from the controller's state."""
        self._updating = True
        try:
            ctl, spec = self.ctl, self.ctl.spec
            has_file = ctl.loaded is not None
            self.import_btn.setEnabled(ctl.is_text)
            self.import_btn.setToolTip(
                "" if ctl.is_text or not has_file else "Only text files have import settings."
            )
            self.file_label.setText(ctl.describe())

            self.plot_type.setCurrentText(spec.plot_type)
            self.x_combo.clear()
            self.x_combo.addItem(ROW_NUMBER, None)
            for c in ctl.columns():
                self.x_combo.addItem(ctl.label(c), c)
            self.x_combo.setCurrentIndex(max(0, self.x_combo.findData(spec.x)))

            self.y_list.clear()
            for c in ctl.numeric_columns():
                item = QListWidgetItem(ctl.label(c))
                item.setData(Qt.ItemDataRole.UserRole, c)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                checked = c in spec.ys
                item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
                self.y_list.addItem(item)

            for combo, value in (
                (self.color_combo, spec.color_by),
                (self.z_combo, spec.z),
                (self.xerr_combo, spec.xerr),
                (self.yerr_combo, spec.yerr),
            ):
                combo.clear()
                combo.addItem(NONE, None)
                for c in ctl.numeric_columns():
                    combo.addItem(ctl.label(c), c)
                combo.setCurrentIndex(max(0, combo.findData(value)))
            self.levels.setValue(spec.levels)
            self._update_enabled()

            self.title_edit.setText(spec.title)
            self.xlabel_edit.setText(spec.xlabel)
            self.ylabel_edit.setText(spec.ylabel)
            self.xlog.setChecked(spec.xlog)
            self.ylog.setChecked(spec.ylog)
            for edit, v in zip(
                (self.xmin, self.xmax, self.ymin, self.ymax), (*spec.xlim, *spec.ylim), strict=True
            ):
                edit.setText("" if v is None else f"{v:g}")
            self.grid.setChecked(spec.grid)
            self.legend.setChecked(spec.legend)
            self.legend_loc.setCurrentText(spec.legend_loc)
            self.show_empty.setChecked(ctl.show_empty)
            self.datasets_panel.refresh()
            self._fill_table()
        finally:
            self._updating = False

    def _fill_table(self) -> None:
        if self.ctl.loaded is None:
            self.model.set_frame(self.model.frame().iloc[0:0])
            return
        df = self.ctl.preview_table(PREVIEW_ROWS)
        self.model.set_frame(df, header_labels(self.ctl.loaded, list(df.columns)))
        self.table.resizeColumnsToContents()

    def checked_ys(self) -> list[str]:
        out = []
        for i in range(self.y_list.count()):
            item = self.y_list.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                out.append(item.data(Qt.ItemDataRole.UserRole))
        return out

    def _on_show_empty(self, show: bool) -> None:
        self.ctl.set_show_empty(show)
        self._refresh_controls()
        self.schedule_replot()

    def _on_mapping(self, *_args) -> None:
        if self._updating:
            return
        spec = self.ctl.update_spec(
            plot_type=self.plot_type.currentText(),
            x=self.x_combo.currentData(),
            ys=self.checked_ys(),
            color_by=self.color_combo.currentData(),
            z=self.z_combo.currentData(),
            xerr=self.xerr_combo.currentData(),
            yerr=self.yerr_combo.currentData(),
            levels=self.levels.value(),
        )
        if self.z_combo.currentData() != spec.z:  # the controller picked a Z column
            self._updating = True
            self.z_combo.setCurrentIndex(max(0, self.z_combo.findData(spec.z)))
            self._updating = False
        self._update_enabled()
        self.formula_panel.refresh()  # the aliases x and y follow the plotted columns
        self.schedule_replot()

    def _on_formula_columns(self) -> None:
        """A formula column was added or removed: new column lists and preview."""
        self._refresh_controls()
        self.formula_panel.refresh()
        self.schedule_replot()

    def _update_enabled(self) -> None:
        """Only the controls that the current plot type uses are enabled."""
        kind = self.plot_type.currentText()
        xyz = kind in XYZ_TYPES
        self.color_combo.setEnabled(kind in DOWNSAMPLED_TYPES)
        self.z_combo.setEnabled(xyz)
        self.levels.setEnabled(kind == "contour")
        self.xerr_combo.setEnabled(kind in ERRORBAR_TYPES and kind != "bar")
        self.yerr_combo.setEnabled(kind in ERRORBAR_TYPES)
        self.x_combo.setEnabled(kind != "histogram")
        if xyz:
            self.y_hint.setText("Y (the first ticked column)")
        elif kind == "histogram":
            self.y_hint.setText("Column (the first ticked one)")
        else:
            self.y_hint.setText("Y (tick one or more)")

    def _on_axes(self, *_args) -> None:
        if self._updating:
            return
        bad = []
        lims = []
        for name, edit in (
            ("X min", self.xmin),
            ("X max", self.xmax),
            ("Y min", self.ymin),
            ("Y max", self.ymax),
        ):
            v = _parse_limit(edit.text())
            if v is _BAD:
                bad.append(name)
                edit.setStyleSheet("background: #fde2e2")
                v = None
            else:
                edit.setStyleSheet("")
            lims.append(v)
        self.ctl.update_spec(
            title=self.title_edit.text(),
            xlabel=self.xlabel_edit.text(),
            ylabel=self.ylabel_edit.text(),
            xlog=self.xlog.isChecked(),
            ylog=self.ylog.isChecked(),
            xlim=(lims[0], lims[1]),
            ylim=(lims[2], lims[3]),
            grid=self.grid.isChecked(),
            legend=self.legend.isChecked(),
            legend_loc=self.legend_loc.currentText(),
        )
        if bad:
            self.statusBar().showMessage(f"Not a number: {', '.join(bad)} (ignored).", 6000)
        self.schedule_replot()

    # ------------------------------------------------------------ plotting

    def schedule_replot(self) -> None:
        self._replot_timer.start()

    def replot(self) -> None:
        self._replot_timer.stop()
        try:
            result = self.ctl.render(self.figure)
        except Exception as e:  # noqa: BLE001 - a plot error must not close the window
            self.figure.clear()
            self.canvas.draw_idle()
            self.last_result = None
            self._set_messages([f"Could not draw the plot: {e}"])
            self.statusBar().showMessage(f"Plot error: {e}")
            return
        self.last_result = result
        self.formula_panel.show_messages()
        if self.tabs.currentIndex() == 2:
            self.fit_panel.refresh()
        self.canvas.draw_idle()
        self.toolbar.update()  # new home view for zoom/pan
        if self.ctl.loaded is not None:
            load_warnings = list(self.ctl.loaded.meta.warnings)
            self._set_messages(load_warnings + result.warnings, self.ctl.dataset_notes())
            self.statusBar().showMessage(f"{self.ctl.describe()}. {result.status()}")
        self.update_title()

    def _set_messages(self, msgs: list[str], notes: list[str] = ()) -> None:
        seen = list(dict.fromkeys(msgs))

        def esc(t: str) -> str:
            return html.escape(t, quote=False)

        lines = [f"<span style='color:#a15c00'>⚠ {esc(m)}</span>" for m in seen]
        lines += [f"<span style='color:#1f5f99'>ℹ {esc(n)}</span>" for n in notes]
        self.messages.setText("<br>".join(lines))


# ---------------------------------------------------------------- helpers

_BAD = object()


def _parse_limit(text: str):
    text = text.strip().replace(",", ".")
    if not text:
        return None
    try:
        v = float(text)
    except ValueError:
        return _BAD
    return v if math.isfinite(v) else _BAD


def _scrolled(w: QWidget) -> QScrollArea:
    scroll = QScrollArea()
    scroll.setWidget(w)
    scroll.setWidgetResizable(True)
    return scroll


def _pair(a: QWidget, b: QWidget) -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.addWidget(a)
    lay.addWidget(b)
    return w


def _added_message(added: list[Path], left_out: list[str], ctl: PlotController) -> str:
    """Status line after adding files: what was added, what not, X switched."""
    n = len(ctl.loaded_datasets)
    parts = []
    if added:
        names = ", ".join(p.name for p in added)
        parts.append(f"Added {names} ({n} file{'s' if n != 1 else ''} in the plot).")
    if left_out:
        parts.append(f"Not added: {', '.join(left_out)}.")
    paths = {p.resolve() for p in added}
    parts += [
        ds.x_switch[1]
        for ds in ctl.loaded_datasets
        if ds.x_switch is not None and ds.path is not None and ds.path.resolve() in paths
    ]
    return " ".join(parts) or "No file was added."


def _local_files(mime) -> list[str]:
    if not mime.hasUrls():
        return []
    return [
        u.toLocalFile() for u in mime.urls() if u.isLocalFile() and Path(u.toLocalFile()).is_file()
    ]
