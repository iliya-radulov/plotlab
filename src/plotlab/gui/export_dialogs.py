"""Dialogs for the export options (figure size and DPI; CSV delimiter and decimal)."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QLabel,
    QSpinBox,
    QVBoxLayout,
)

from plotlab.export import DATASET_MODES, CsvOptions, ExportError, FigureOptions

FORMATS = {"PNG image": "png", "PDF (vector)": "pdf", "SVG (vector)": "svg"}
DELIMITERS = {"Comma ,": ",", "Semicolon ;": ";", "Tab": "\t", "Space": " "}
DECIMALS = {"Point .": ".", "Comma ,": ","}


class FigureExportDialog(QDialog):
    def __init__(self, options: FigureOptions, fmt: str = "png", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Export plot")
        self.format = QComboBox()
        for label, key in FORMATS.items():
            self.format.addItem(label, key)
        self.width = QDoubleSpinBox(decimals=2, minimum=0.5, maximum=200, singleStep=0.5)
        self.height = QDoubleSpinBox(decimals=2, minimum=0.5, maximum=200, singleStep=0.5)
        self.unit = QComboBox()
        self.unit.addItem("cm", "cm")
        self.unit.addItem("inch", "in")
        self.dpi = QSpinBox(minimum=10, maximum=2400, singleStep=50)
        self.transparent = QCheckBox("Transparent background")
        self.pixels = QLabel()
        self.pixels.setStyleSheet("color: #666")
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Export…")
        form = QFormLayout()
        form.addRow("Format", self.format)
        form.addRow("Width", self.width)
        form.addRow("Height", self.height)
        form.addRow("Unit", self.unit)
        form.addRow("DPI", self.dpi)
        form.addRow(self.transparent)
        form.addRow(self.pixels)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(buttons)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.set_options(options, fmt)
        for w in (self.width, self.height, self.dpi):
            w.valueChanged.connect(self._show_pixels)
        self.unit.currentIndexChanged.connect(self._on_unit)
        self.format.currentIndexChanged.connect(self._show_pixels)
        self._unit = options.unit

    def set_options(self, o: FigureOptions, fmt: str) -> None:
        self.format.setCurrentIndex(max(0, self.format.findData(fmt)))
        self.unit.setCurrentIndex(max(0, self.unit.findData(o.unit)))
        self.width.setValue(o.width)
        self.height.setValue(o.height)
        self.dpi.setValue(int(o.dpi))
        self.transparent.setChecked(o.transparent)
        self._show_pixels()

    def options(self) -> FigureOptions:
        return FigureOptions(
            self.width.value(),
            self.height.value(),
            self.unit.currentData(),
            self.dpi.value(),
            self.transparent.isChecked(),
        )

    def fmt(self) -> str:
        return self.format.currentData()

    def _on_unit(self, *_args) -> None:
        """Keep the physical size when the unit changes."""
        new = self.unit.currentData()
        if new != self._unit:
            f = 1 / 2.54 if new == "in" else 2.54
            self.width.setValue(self.width.value() * f)
            self.height.setValue(self.height.value() * f)
            self._unit = new
        self._show_pixels()

    def _show_pixels(self, *_args) -> None:
        o = self.options()
        try:
            o.check()
        except ExportError as e:
            self.pixels.setText(str(e))
            return
        w, h = o.pixels()
        if self.fmt() == "png":
            self.pixels.setText(f"{w} x {h} pixels")
        else:
            self.pixels.setText("Vector format; DPI only matters for images inside it.")


class CsvExportDialog(QDialog):
    def __init__(self, options: CsvOptions, parent=None, several: bool = False):
        super().__init__(parent)
        self.setWindowTitle("Export plotted data")
        self.delimiter = QComboBox()
        for label, key in DELIMITERS.items():
            self.delimiter.addItem(label, key)
        self.decimal = QComboBox()
        for label, key in DECIMALS.items():
            self.decimal.addItem(label, key)
        self.comment = QCheckBox("Comment lines (# ...) with the source file and formulas")
        self.datasets = QComboBox()
        for key, label in DATASET_MODES.items():
            self.datasets.addItem(label, key)
        self.datasets.setVisible(several)
        self.formula_grid = QCheckBox(
            "Also the formula on a dense X grid (second file …_formula_grid.csv)"
        )
        self.problem = QLabel()
        self.problem.setStyleSheet("color: #b00020")
        note = QLabel(
            "Exports X, the Y columns, error / color / Z columns, formula columns and "
            "the formula and fit curves, for every row. Column names include units.",
            wordWrap=True,
        )
        note.setStyleSheet("color: #666")
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Export…")
        form = QFormLayout()
        form.addRow("Delimiter", self.delimiter)
        form.addRow("Decimal separator", self.decimal)
        if several:
            form.addRow("All visible datasets", self.datasets)
        form.addRow(self.comment)
        form.addRow(self.formula_grid)
        lay = QVBoxLayout(self)
        lay.addWidget(note)
        lay.addLayout(form)
        lay.addWidget(self.problem)
        lay.addWidget(self.buttons)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.set_options(options)
        self.delimiter.currentIndexChanged.connect(self._check)
        self.decimal.currentIndexChanged.connect(self._check)
        self._check()

    def set_options(self, o: CsvOptions) -> None:
        self.delimiter.setCurrentIndex(max(0, self.delimiter.findData(o.delimiter)))
        self.decimal.setCurrentIndex(max(0, self.decimal.findData(o.decimal)))
        self.comment.setChecked(o.comment_header)
        self.formula_grid.setChecked(o.formula_grid)
        self.datasets.setCurrentIndex(max(0, self.datasets.findData(o.datasets)))

    def options(self) -> CsvOptions:
        return CsvOptions(
            self.delimiter.currentData(),
            self.decimal.currentData(),
            self.comment.isChecked(),
            self.formula_grid.isChecked(),
            self.datasets.currentData(),
        )

    def _check(self, *_args) -> None:
        try:
            self.options().check()
            self.problem.clear()
            ok = True
        except ExportError as e:
            self.problem.setText(str(e))
            ok = False
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(ok)
