"""The "Fit" tab: fit the formula of the Formula tab to the plotted Y.

All logic is in :class:`~plotlab.gui.fit_controller.FitController`.
"""

from __future__ import annotations

import html
from collections.abc import Callable

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from plotlab.formula import FormulaError
from plotlab.gui.fit_controller import FitController

PARAM_HEADERS = ["Parameter", "Fit", "Start", "Min", "Max"]
RANGE_BY = {"X values": "x", "Rows": "rows"}
# Start is the parameter value of the Formula tab (editing either changes both).


class FitPanel(QWidget):
    def __init__(
        self,
        ft: FitController,
        changed: Callable[[], None],
        view_xlim: Callable[[], tuple[float, float]],
        params_changed: Callable[[], None],
    ):
        """``changed()`` asks for a replot, ``view_xlim()`` gives the zoomed X range,
        ``params_changed()`` tells the Formula tab that parameter values changed."""
        super().__init__()
        self.ft = ft
        self._changed = changed
        self._view_xlim = view_xlim
        self._params_changed = params_changed
        self._updating = False
        self._build()
        self.refresh()

    def _build(self) -> None:
        self.what = QLabel(wordWrap=True)
        self.params = QTableWidget(0, len(PARAM_HEADERS))
        self.params.setHorizontalHeaderLabels(PARAM_HEADERS)
        self.params.verticalHeader().setVisible(False)
        self.params.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.params.setMinimumHeight(110)
        p_box = QGroupBox("Parameters")
        hint = QLabel("Start = the value in the Formula tab. Blank min / max = no bound.")
        hint.setStyleSheet("color: #666")
        pl = QVBoxLayout(p_box)
        pl.addWidget(self.what)
        pl.addWidget(self.params)
        pl.addWidget(hint)

        self.range_by = QComboBox()
        for label, key in RANGE_BY.items():
            self.range_by.addItem(label, key)
        self.xmin = QLineEdit(placeholderText="all")
        self.xmax = QLineEdit(placeholderText="all")
        self.use_zoom = QPushButton("Use current zoom")
        self.clear_range = QPushButton("All data")
        self.range_info = QLabel(wordWrap=True)
        self.range_info.setStyleSheet("color: #666")
        r_box = QGroupBox("Fit range")
        rl = QFormLayout(r_box)
        rl.addRow("Range by", self.range_by)
        row = QHBoxLayout()
        row.addWidget(self.xmin)
        row.addWidget(QLabel("to"))
        row.addWidget(self.xmax)
        rl.addRow(row)
        row = QHBoxLayout()
        row.addWidget(self.use_zoom)
        row.addWidget(self.clear_range)
        rl.addRow(row)
        rl.addRow(self.range_info)

        self.run_btn = QPushButton("Fit")
        self.run_btn.setDefault(True)
        self.show_fit = QCheckBox("Show fitted curve", checked=self.ft.show_fit)
        self.show_residuals = QCheckBox("Show residuals", checked=self.ft.show_residuals)
        self.message = QLabel(wordWrap=True)
        self.message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.results = QTableWidget(0, 3)
        self.results.setHorizontalHeaderLabels(["Parameter", "Value", "Std. error"])
        self.results.verticalHeader().setVisible(False)
        self.results.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.results.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.results.setMinimumHeight(110)
        self.stats = QLabel(textInteractionFlags=Qt.TextInteractionFlag.TextSelectableByMouse)
        self.apply_btn = QPushButton("Use fitted values in the Formula tab")
        o_box = QGroupBox("Result")
        ol = QVBoxLayout(o_box)
        row = QHBoxLayout()
        row.addWidget(self.run_btn)
        row.addWidget(self.show_fit)
        row.addWidget(self.show_residuals)
        ol.addLayout(row)
        ol.addWidget(self.message)
        ol.addWidget(self.results)
        ol.addWidget(self.stats)
        ol.addWidget(self.apply_btn)

        lay = QVBoxLayout(self)
        for w in (p_box, r_box, o_box):
            lay.addWidget(w)
        lay.addStretch()

        self.params.itemChanged.connect(self._on_param_item)
        self.xmin.editingFinished.connect(self._on_range)
        self.xmax.editingFinished.connect(self._on_range)
        self.use_zoom.clicked.connect(self._on_zoom)
        self.range_by.currentIndexChanged.connect(self._on_range_by)
        self.clear_range.clicked.connect(self._on_clear_range)
        self.run_btn.clicked.connect(self.run)
        self.show_fit.toggled.connect(self._on_show)
        self.show_residuals.toggled.connect(self._on_show)
        self.apply_btn.clicked.connect(self.apply_values)

    # ------------------------------------------------------------ state -> widgets

    def refresh(self) -> None:
        """After a change of formula, parameters, file or mapping."""
        ft = self.ft
        fc = ft.fc
        self._updating = True
        try:
            if fc.ctl.loaded is None:
                self.what.setText("Open a file first.")
            elif fc.parsed is None:
                self.what.setText("Type a formula in the Formula tab first.")
            else:
                try:
                    target = fc.ctl.label(ft.target_column())
                except FormulaError as e:
                    target = f"(no column: {e})"
                text = html.escape(fc.text)
                self.what.setText(f"Fits <b>{text}</b><br>to <b>{html.escape(target)}</b>.")
            names = ft.parameter_names()
            self.params.setRowCount(len(names))
            for i, name in enumerate(names):
                p = fc.params[name]
                lo, hi = ft.bounds.get(name, (-np.inf, np.inf))
                cells = [
                    _item(name, editable=False),
                    _check(name not in ft.fixed),
                    _item(f"{p.value:.6g}"),
                    _item("" if np.isinf(lo) else f"{lo:g}"),
                    _item("" if np.isinf(hi) else f"{hi:g}"),
                ]
                for col, cell in enumerate(cells):
                    cell.setData(Qt.ItemDataRole.UserRole, name)
                    self.params.setItem(i, col, cell)
            self.range_by.setCurrentIndex(self.range_by.findData(ft.range_by))
            for box, on in ((self.show_fit, ft.show_fit), (self.show_residuals, ft.show_residuals)):
                box.blockSignals(True)
                box.setChecked(on)
                box.blockSignals(False)
            lo, hi = ft.range_text()
            self.xmin.setText(lo)
            self.xmax.setText(hi)
            self._show_range_info()
            self.run_btn.setEnabled(fc.parsed is not None and fc.ctl.loaded is not None)
            self._show_result()
        finally:
            self._updating = False

    def _show_result(self) -> None:
        r = self.ft.result
        current = self.ft.current_result()
        self.apply_btn.setEnabled(current is not None)
        if r is None:
            self.message.clear()
            self.results.setRowCount(0)
            self.stats.clear()
            return
        if not r.ok:
            self.message.setStyleSheet("color: #b00020")
            self.message.setText(f"Fit failed: {r.message}")
            self.results.setRowCount(0)
            self.stats.clear()
            return
        stale = current is None
        self.message.setStyleSheet("color: #a15c00" if (r.warnings or stale) else "")
        lines = [r.message] + [f"⚠ {w}" for w in r.warnings]
        if stale:
            lines.append("⚠ The formula, file or X changed since this fit; press Fit again.")
        self.message.setText("<br>".join(lines))
        self.results.setRowCount(len(r.fitted))
        for i, name in enumerate(r.fitted):
            err = r.stderr.get(name, float("nan"))
            for col, text in enumerate(
                (name, f"{r.values[name]:.6g}", "n/a" if np.isnan(err) else f"{err:.3g}")
            ):
                self.results.setItem(i, col, _item(text, editable=False))
        self.stats.setText(
            f"R² = {r.r_squared:.6g}    RMSE = {r.rmse:.4g}    points = {r.n_points}"
        )

    # ------------------------------------------------------------ widgets -> state

    def _on_param_item(self, item: QTableWidgetItem) -> None:
        if self._updating:
            return
        name = item.data(Qt.ItemDataRole.UserRole)
        col = item.column()
        if col == 1:
            self.ft.set_fitted(name, item.checkState() == Qt.CheckState.Checked)
            return
        if col == 2:
            try:
                self.ft.fc.set_param(name, float(item.text().strip().replace(",", ".")))
            except (ValueError, FormulaError):
                self._fail(f"Start value of {name}: not a number.")
                return
            self.message.clear()
            self._params_changed()
            self._changed()
            return
        if col in (3, 4):
            row = item.row()
            texts = [self.params.item(row, c).text().strip().replace(",", ".") for c in (3, 4)]
            try:
                lo, hi = (float(t) if t else None for t in texts)
                self.ft.set_bounds(name, lo, hi)
            except (ValueError, FormulaError) as e:
                self._fail(f"Bounds of {name}: {e}")
                return
            self.message.clear()

    def _show_range_info(self) -> None:
        if self.ft.range_by == "rows":
            info = self.ft.range_summary()
            if self.ft.ctl.spec.x is not None:
                info += " Rows count from 1. To pick them by zooming, plot X = (row number)."
        else:
            info = "Blank = open end. For a date X, type dates (2020-01-01 12:00)."
        self.range_info.setText(info)

    def _on_range_by(self, *_args) -> None:
        if self._updating:
            return
        self.ft.set_range_by(self.range_by.currentData())
        self.refresh()

    def _on_range(self) -> bool:
        if self._updating:
            return True
        try:
            self.ft.set_range_text(self.xmin.text(), self.xmax.text())
        except FormulaError as e:
            self._fail(f"Fit range: {e}")
            return False
        self.message.clear()
        self._show_range_info()
        return True

    def _on_zoom(self) -> None:
        try:
            self.ft.range_from_view(self._view_xlim())
        except (FormulaError, ValueError, OverflowError) as e:
            self._fail(f"Fit range: {e}")
            return
        self.refresh()

    def _on_clear_range(self) -> None:
        self.ft.clear_range()
        self.refresh()

    def _on_show(self, *_args) -> None:
        self.ft.show_fit = self.show_fit.isChecked()
        self.ft.show_residuals = self.show_residuals.isChecked()
        self._changed()

    def run(self) -> None:
        if not self._on_range():
            return
        self.ft.run()
        self.refresh()
        self._changed()

    def apply_values(self) -> None:
        try:
            self.ft.apply_values()
        except FormulaError as e:
            self._fail(str(e))
            return
        self._params_changed()
        self.refresh()
        self._changed()

    def _fail(self, text: str) -> None:
        self.message.setStyleSheet("color: #b00020")
        self.message.setText(text)


def _item(text: str, editable: bool = True) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    if not editable:
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
    return item


def _check(on: bool) -> QTableWidgetItem:
    item = QTableWidgetItem()
    item.setFlags((item.flags() | Qt.ItemFlag.ItemIsUserCheckable) & ~Qt.ItemFlag.ItemIsEditable)
    item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
    return item
