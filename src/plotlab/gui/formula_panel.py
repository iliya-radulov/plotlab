"""The "Formula" tab: formula input with preview, aliases, parameters, curve and columns.

All logic is in :class:`~plotlab.gui.formula_controller.FormulaController`; this
widget only shows its state and passes edits on. Bad input is shown in red here and
never raises.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QSlider,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from plotlab import formula as fm
from plotlab.formula import FormulaError
from plotlab.gui.formula_controller import ROW, FormulaController

SLIDER_STEPS = 1000
MODES = {"LaTeX": "latex", "Plain text": "text"}
CURVE_ON = {"data X (every row)": False, "dense grid of X": True}

HELP = (
    "LaTeX, e.g. <code>y = A \\sin(\\omega x) + c</code>, "
    "<code>\\frac{\\sqrt{M}}{H}</code>, <code>\\exp(-x/\\tau)</code>. "
    "Date/time: <code>\\operatorname{hour}(t)</code>, weekday, dayofyear, date. "
    "Write 10<sup>3</sup> as <code>10^{3}</code>, not 1e3."
)
HELP_TEXT = (
    "Plain text, e.g. <code>A*sin(omega*x) + c</code>, <code>x^2</code>, <code>1.5e3</code>, "
    "<code>hour(t)</code>. Only names, numbers, + - * / ^ ** ( ) and known functions."
)


class FormulaPanel(QWidget):
    def __init__(self, fc: FormulaController, changed: Callable[[], None], columns_changed):
        """``changed()`` asks for a replot; ``columns_changed()`` for new column lists."""
        super().__init__()
        self.fc = fc
        self._changed = changed
        self._columns_changed = columns_changed
        self._updating = False
        self._param_rows: dict[str, tuple[QLineEdit, QSlider, QLineEdit, QLineEdit]] = {}
        self._parse_timer = QTimer(self, singleShot=True, interval=250)
        self._parse_timer.timeout.connect(self.parse_now)
        self._build()
        self.refresh()

    # ------------------------------------------------------------ layout

    def _build(self) -> None:
        self.mode = QComboBox()
        self.mode.addItems(list(MODES))
        self.input = QLineEdit(placeholderText=r"y = A \sin(\omega x) + c")
        self.help = QLabel(HELP, wordWrap=True)
        self.help.setStyleSheet("color: #666")
        self.preview = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumHeight(44)
        self.uses = QLabel(wordWrap=True)
        self.error = QLabel(wordWrap=True)
        self.error.setStyleSheet("color: #b00020")
        self.error.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        f_box = QGroupBox("Formula")
        fl = QVBoxLayout(f_box)
        row = QHBoxLayout()
        row.addWidget(self.mode)
        row.addWidget(self.input, 1)
        fl.addLayout(row)
        fl.addWidget(self.preview)
        fl.addWidget(self.uses)
        fl.addWidget(self.error)
        fl.addWidget(self.help)

        self.alias_table = QTableWidget(0, 2)
        self.alias_table.setHorizontalHeaderLabels(["Name in formula", "Column"])
        self.alias_table.horizontalHeader().setStretchLastSection(True)
        self.alias_table.verticalHeader().setVisible(False)
        self.alias_table.setMinimumHeight(120)
        a_box = QGroupBox("Variables (double-click a name to change it)")
        al = QVBoxLayout(a_box)
        al.addWidget(self.alias_table)

        self.params_box = QGroupBox("Parameters")
        self.params_grid = QGridLayout(self.params_box)
        self.no_params = QLabel("Every name that is not a variable becomes a parameter.")
        self.no_params.setStyleSheet("color: #666")

        self.show_curve = QCheckBox("Add as plot curve")
        self.curve_on = QComboBox()
        self.curve_on.addItems(list(CURVE_ON))
        self.grid_points = QSpinBox(minimum=10, maximum=100_000, value=self.fc.grid_points)
        self.col_name = QLineEdit(placeholderText="new column name")
        self.col_unit = QLineEdit(placeholderText="unit (optional)")
        self.add_col = QPushButton("Add as column")
        self.columns = QListWidget()
        self.columns.setMaximumHeight(80)
        self.remove_col = QPushButton("Remove selected column")
        o_box = QGroupBox("Output")
        ol = QFormLayout(o_box)
        ol.addRow(self.show_curve)
        ol.addRow("Evaluate on", self.curve_on)
        ol.addRow("Grid points", self.grid_points)
        name_row = QHBoxLayout()
        name_row.addWidget(self.col_name, 2)
        name_row.addWidget(self.col_unit, 1)
        ol.addRow(name_row)
        ol.addRow(self.add_col)
        ol.addRow(QLabel("Formula columns:"))
        ol.addRow(self.columns)
        ol.addRow(self.remove_col)

        self.messages = QLabel(wordWrap=True)
        self.messages.setStyleSheet("color: #a15c00")

        lay = QVBoxLayout(self)
        for w in (f_box, a_box, self.params_box, o_box, self.messages):
            lay.addWidget(w)
        lay.addStretch()

        self.input.textChanged.connect(lambda _t: self._parse_timer.start())
        self.input.returnPressed.connect(self.parse_now)
        self.mode.currentTextChanged.connect(self._on_mode)
        self.alias_table.itemChanged.connect(self._on_alias)
        self.show_curve.toggled.connect(self._on_output)
        self.curve_on.currentTextChanged.connect(self._on_output)
        self.grid_points.valueChanged.connect(self._on_output)
        self.add_col.clicked.connect(self.add_column)
        self.remove_col.clicked.connect(self.remove_column)

    # ------------------------------------------------------------ state -> widgets

    def load_state(self) -> None:
        """Show the controller's formula and output settings (after a session load)."""
        fc = self.fc
        widgets = (self.mode, self.input, self.show_curve, self.curve_on, self.grid_points)
        for w in widgets:
            w.blockSignals(True)
        try:
            mode_label = next(k for k, v in MODES.items() if v == fc.mode)
            self.mode.setCurrentText(mode_label)
            self.help.setText(HELP if fc.mode == "latex" else HELP_TEXT)
            self.input.setText(fc.text)
            self.show_curve.setChecked(fc.show_curve)
            grid_label = next(k for k, v in CURVE_ON.items() if v == fc.on_grid)
            self.curve_on.setCurrentText(grid_label)
            self.grid_points.setValue(fc.grid_points)
            self.grid_points.setEnabled(fc.on_grid)
        finally:
            for w in widgets:
                w.blockSignals(False)
        self._parse_timer.stop()
        self._param_rows = {None: None}  # forces a rebuild of the rows with the loaded values
        self.refresh()

    def refresh(self) -> None:
        """After a new file or a new X/Y mapping: aliases, parse again, parameters."""
        self.fc.refresh()
        self._fill_aliases()
        self._show_parse_result()
        self.columns.clear()
        self.columns.addItems([c.name for c in self.fc.columns_made])
        has_file = self.fc.ctl.loaded is not None
        for w in (self.add_col, self.show_curve):
            w.setEnabled(has_file)

    def _fill_aliases(self) -> None:
        self._updating = True
        try:
            aliases = self.fc.aliases()
            self.alias_table.setRowCount(len(aliases))
            for i, (alias, col) in enumerate(aliases.items()):
                a = QTableWidgetItem(alias)
                a.setData(Qt.ItemDataRole.UserRole, col)
                a.setToolTip(f"In LaTeX: {fm.latex_name(alias)}")
                if col == ROW:  # built in: row (and x while X is the row number)
                    a.setFlags(a.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    a.setToolTip("Built in: the row number 1, 2, 3, ... (cannot be renamed)")
                c = QTableWidgetItem(
                    "row number (1, 2, 3, …)" if col == ROW else self.fc.ctl.label(col)
                )
                c.setFlags(c.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.alias_table.setItem(i, 0, a)
                self.alias_table.setItem(i, 1, c)
            self.alias_table.resizeColumnToContents(0)
        finally:
            self._updating = False

    def _show_parse_result(self) -> None:
        fc = self.fc
        used = fc.used_columns()
        self.uses.setText(
            "Columns: "
            + ", ".join(
                f"<b>{a}</b> = {'row number' if c == ROW else fc.ctl.label(c)}" for a, c in used
            )
            if used
            else ""
        )
        if fc.error:
            self.error.setText(fc.error)
            self.preview.clear()
        else:
            self.error.clear()
            latex = fc.preview_latex()
            png = (
                fm.render_latex_png(latex, dpi=int(110 * self.devicePixelRatioF()))
                if latex
                else None
            )
            if png:
                pix = QPixmap()
                pix.loadFromData(png)
                pix.setDevicePixelRatio(self.devicePixelRatioF())
                self.preview.setPixmap(pix)
            else:
                self.preview.setText(latex or "")
        self._fill_params()

    def _fill_params(self) -> None:
        params = self.fc.parameters()
        names = [p.name for p in params]
        if names != list(self._param_rows):  # rebuild only when the set changes
            while self.params_grid.count():
                w = self.params_grid.takeAt(0).widget()
                if w is not None:
                    w.setParent(None)
            self._param_rows = {}
            if not params:
                self.params_grid.addWidget(QLabel(self.no_params.text()), 0, 0, 1, 5)
            for col, head in enumerate(("", "value", "", "min", "max")):
                if params and head:
                    self.params_grid.addWidget(QLabel(head), 0, col)
            for i, p in enumerate(params, start=1):
                value, lo, hi = QLineEdit(), QLineEdit(), QLineEdit()
                for e in (value, lo, hi):
                    e.setMaximumWidth(80)
                slider = QSlider(Qt.Orientation.Horizontal)
                slider.setRange(0, SLIDER_STEPS)
                slider.setMinimumWidth(100)
                self.params_grid.addWidget(QLabel(p.name), i, 0)
                self.params_grid.addWidget(value, i, 1)
                self.params_grid.addWidget(slider, i, 2)
                self.params_grid.addWidget(lo, i, 3)
                self.params_grid.addWidget(hi, i, 4)
                self._param_rows[p.name] = (value, slider, lo, hi)
                value.editingFinished.connect(lambda n=p.name: self._on_value(n))
                lo.editingFinished.connect(lambda n=p.name: self._on_range(n))
                hi.editingFinished.connect(lambda n=p.name: self._on_range(n))
                slider.valueChanged.connect(lambda pos, n=p.name: self._on_slider(n, pos))
        for p in params:
            self._show_param(p.name)

    def _show_param(self, name: str) -> None:
        p = self.fc.params[name]
        value, slider, lo, hi = self._param_rows[name]
        self._updating = True
        try:
            value.setText(f"{p.value:.6g}")
            lo.setText(f"{p.lo:g}")
            hi.setText(f"{p.hi:g}")
            for e in (value, lo, hi):
                e.setStyleSheet("")
            slider.setValue(round((p.value - p.lo) / (p.hi - p.lo) * SLIDER_STEPS))
        finally:
            self._updating = False

    def show_messages(self) -> None:
        """Messages from the last evaluation (NaN counts and so on)."""
        self.messages.setText("<br>".join(f"⚠ {m}" for m in self.fc.messages))

    # ------------------------------------------------------------ widgets -> state

    def parse_now(self) -> None:
        self._parse_timer.stop()
        self.fc.set_formula(self.input.text(), MODES[self.mode.currentText()])
        self._show_parse_result()
        self.messages.clear()
        self._changed()

    def _on_mode(self, text: str) -> None:
        self.help.setText(HELP if MODES[text] == "latex" else HELP_TEXT)
        self.input.setPlaceholderText(
            r"y = A \sin(\omega x) + c" if MODES[text] == "latex" else "y = A*sin(omega*x) + c"
        )
        self.parse_now()

    def _on_alias(self, item: QTableWidgetItem) -> None:
        if self._updating or item.column() != 0:
            return
        col = item.data(Qt.ItemDataRole.UserRole)
        try:
            self.fc.set_alias(col, item.text())
        except FormulaError as e:
            self.error.setText(str(e))
            self._fill_aliases()  # put the old name back
            return
        self._fill_aliases()
        self._show_parse_result()
        self._changed()

    def _on_slider(self, name: str, pos: int) -> None:
        if self._updating:
            return
        p = self.fc.params[name]
        self.fc.set_param(name, p.lo + (p.hi - p.lo) * pos / SLIDER_STEPS)
        value = self._param_rows[name][0]
        self._updating = True
        value.setText(f"{self.fc.params[name].value:.6g}")
        self._updating = False
        self._changed()

    def _on_value(self, name: str) -> None:
        if self._updating:
            return
        edit = self._param_rows[name][0]
        try:
            self.fc.set_param(name, float(edit.text().replace(",", ".")))
        except (ValueError, FormulaError):
            edit.setStyleSheet("background: #fde2e2")
            return
        self._show_param(name)
        self._changed()

    def _on_range(self, name: str) -> None:
        if self._updating:
            return
        _, _, lo, hi = self._param_rows[name]
        try:
            self.fc.set_param(
                name, lo=float(lo.text().replace(",", ".")), hi=float(hi.text().replace(",", "."))
            )
        except (ValueError, FormulaError):
            lo.setStyleSheet("background: #fde2e2")
            hi.setStyleSheet("background: #fde2e2")
            return
        p = self.fc.params[name]
        if not p.lo <= p.value <= p.hi:  # keep the value inside the new range
            self.fc.params[name].value = min(max(p.value, p.lo), p.hi)
            self._changed()
        self._show_param(name)

    def _on_output(self, *_args) -> None:
        self.fc.show_curve = self.show_curve.isChecked()
        self.fc.on_grid = CURVE_ON[self.curve_on.currentText()]
        self.fc.grid_points = self.grid_points.value()
        self.grid_points.setEnabled(self.fc.on_grid)
        self._changed()

    def add_column(self) -> None:
        try:
            msgs = self.fc.add_column(self.col_name.text(), self.col_unit.text())
        except FormulaError as e:
            self.error.setText(f"Column not added: {e}")
            return
        self.error.clear()
        name = self.col_name.text().strip()
        self.columns.addItem(name)
        self.col_name.clear()
        self.col_unit.clear()
        self.messages.setText("<br>".join([f"Added column {name!r}."] + [f"⚠ {m}" for m in msgs]))
        self._columns_changed()

    def remove_column(self) -> None:
        item = self.columns.currentItem()
        if item is None:
            return
        self.fc.remove_column(item.text())
        self.columns.takeItem(self.columns.row(item))
        self._columns_changed()
