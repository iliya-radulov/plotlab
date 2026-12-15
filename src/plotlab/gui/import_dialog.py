"""The "Import settings" dialog: what was detected, every option, and a live preview.

Changing any field re-reads the file (through ``PlotController.preview``) and
refreshes the preview at once. Nothing changes in the main window until OK.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableView,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from plotlab.gui.controller import PREVIEW_ROWS, PlotController
from plotlab.gui.table_model import DataFrameModel
from plotlab.loaders import LoadedData, LoadError
from plotlab.loaders.options import DELIMITER_LABELS, WHITESPACE, ImportOptions

ENCODINGS = ["utf-8", "utf-8-sig", "iso-8859-1", "cp1252"]
DELIMITERS = [",", ";", "\t", WHITESPACE]
RAW_LINES = 300


def header_labels(d: LoadedData, columns: list[str]) -> list[str]:
    """Column headers for previews: the name, plus the unit on a second line."""
    out = []
    for c in columns:
        label = d.axis_label(c)
        out.append(c if label == c else f"{c}\n[{d.unit(c)}]")
    return out


class ImportDialog(QDialog):
    def __init__(self, controller: PlotController, parent: QWidget | None = None):
        super().__init__(parent)
        self.ctl = controller
        self.setWindowTitle(f"Import settings: {controller.path.name if controller.path else ''}")
        self.resize(1100, 700)
        start = controller.options or controller.detected or ImportOptions()
        # date handling to restore when "Convert dates" is ticked again
        src = start if (start.parse_dates or start.combine_date_time) else controller.detected
        self._dates = (src.parse_dates, src.combine_date_time) if src else ((), None)
        self.last_preview: LoadedData | None = None
        self._quotechar: str | None = start.quotechar
        self._hidden: set[str] = set(controller.hidden)
        self._loading = True  # no previews while the widgets are being built
        self.error: str | None = None

        self._timer = QTimer(self, singleShot=True, interval=150)
        self._timer.timeout.connect(self.refresh_preview)
        self._build()
        self.set_options(start)
        self.refresh_preview()

    # ------------------------------------------------------------ layout

    def _build(self) -> None:
        form = QFormLayout()
        self.encoding = QComboBox(editable=True)
        self.encoding.addItems(ENCODINGS)
        self.delimiter = QComboBox()
        for d in DELIMITERS:
            self.delimiter.addItem(DELIMITER_LABELS[d], d)
        self.decimal = QComboBox()
        self.decimal.addItem(". (point)", ".")
        self.decimal.addItem(", (comma)", ",")
        self.skip_rows = QSpinBox(maximum=10_000_000)
        self.has_header = QCheckBox("Header row")
        self.header_row = QSpinBox(minimum=1, maximum=10_000_000)
        self.has_units = QCheckBox("Units row")
        self.units_row = QSpinBox(minimum=1, maximum=10_000_000)
        self.comment = QLineEdit(placeholderText="none")
        self.skip_footer = QSpinBox(maximum=10_000_000)
        self.convert_dates = QCheckBox("Convert date/time columns")
        self.names = QPlainTextEdit(placeholderText="from the header row (or col1, col2, ...)")
        self.names.setMaximumHeight(110)

        form.addRow("Encoding", self.encoding)
        form.addRow("Delimiter", self.delimiter)
        form.addRow("Decimal separator", self.decimal)
        form.addRow("Skip first lines", self.skip_rows)
        form.addRow(self.has_header, self.header_row)
        form.addRow(self.has_units, self.units_row)
        form.addRow("Comment prefix", self.comment)
        form.addRow("Skip last lines", self.skip_footer)
        form.addRow(self.convert_dates)
        form.addRow(QLabel("Column names, one per line\n(override; blank = from file)"))
        form.addRow(self.names)
        hint = QLabel("Header and units rows are counted after the skipped lines.")
        hint.setWordWrap(True)
        form.addRow(hint)

        settings = QGroupBox("Settings")
        settings.setLayout(form)

        self.detected_label = QLabel(wordWrap=True)
        self.detected_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        detected = QGroupBox("Detected")
        QVBoxLayout(detected).addWidget(self.detected_label)

        self.presets = QComboBox()
        self.apply_preset_btn = QPushButton("Apply")
        self.save_preset_btn = QPushButton("Save as preset…")
        self.delete_preset_btn = QPushButton("Delete")
        prow = QHBoxLayout()
        for w in (self.presets, self.apply_preset_btn, self.delete_preset_btn):
            prow.addWidget(w)
        controller = self.ctl
        active = controller.active_preset()
        self.remember = QCheckBox("Remember for this pattern")
        self.remember.setToolTip(
            "Save these import settings, the hidden columns and the last X/Y mapping\n"
            "for files matching the pattern; they are used again when such a file is opened."
        )
        self.remember.setChecked(bool(active and active.remember))
        self.remember_pattern = QLineEdit(
            active.pattern if active else controller.default_pattern()
        )
        rrow = QHBoxLayout()
        rrow.addWidget(self.remember)
        rrow.addWidget(self.remember_pattern)
        pbox = QGroupBox("Presets")
        pl = QVBoxLayout(pbox)
        pl.addLayout(rrow)
        pl.addLayout(prow)
        pl.addWidget(self.save_preset_btn)

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.addWidget(detected)
        ll.addWidget(settings)
        ll.addWidget(pbox)
        ll.addStretch()

        self.messages = QLabel(wordWrap=True)
        self.messages.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.model = DataFrameModel()
        self.table = QTableView()
        self.table.setModel(self.model)
        self.raw = QPlainTextEdit(readOnly=True)
        self.raw.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        font = self.raw.font()
        font.setFamily("Menlo")
        font.setStyleHint(font.StyleHint.Monospace)
        self.raw.setFont(font)
        self.tabs = QTabWidget()
        self.tabs.addTab(self.table, f"Table preview (first {PREVIEW_ROWS} rows)")
        self.tabs.addTab(self.raw, f"Raw file (first {RAW_LINES} lines)")
        self.column_list = QListWidget()
        self.column_list.itemChanged.connect(self._column_toggled)
        self.tabs.addTab(self.column_list, "Columns to show")
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(self.messages)
        rl.addWidget(self.tabs)

        split = QSplitter()
        split.addWidget(left)
        split.addWidget(right)
        split.setStretchFactor(1, 1)
        split.setSizes([380, 720])

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.reset_btn = self.buttons.addButton(
            "Reset to detected", QDialogButtonBox.ButtonRole.ResetRole
        )
        layout = QVBoxLayout(self)
        layout.addWidget(split)
        layout.addWidget(self.buttons)

        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.reset_btn.clicked.connect(self.reset_to_detected)
        self.apply_preset_btn.clicked.connect(self.apply_selected_preset)
        self.save_preset_btn.clicked.connect(self.ask_save_preset)
        self.delete_preset_btn.clicked.connect(self.delete_selected_preset)

        for w in (self.encoding, self.delimiter, self.decimal):
            w.currentIndexChanged.connect(self.changed)
        self.encoding.editTextChanged.connect(self.changed)
        for w in (self.skip_rows, self.header_row, self.units_row, self.skip_footer):
            w.valueChanged.connect(self.changed)
        for w in (self.has_header, self.has_units, self.convert_dates):
            w.toggled.connect(self.changed)
        self.comment.textChanged.connect(self.changed)
        self.names.textChanged.connect(self.changed)
        self.encoding.currentTextChanged.connect(lambda _: self._show_raw())

        self._show_detected()
        self._fill_presets()

    # ------------------------------------------------------------ options <-> widgets

    def options(self) -> ImportOptions:
        names = [n.strip() for n in self.names.toPlainText().splitlines() if n.strip()]
        parse_dates, combine = self._dates if self.convert_dates.isChecked() else ((), None)
        return ImportOptions(
            encoding=self.encoding.currentText().strip() or "utf-8",
            delimiter=self.delimiter.currentData(),
            decimal=self.decimal.currentData(),
            skip_rows=self.skip_rows.value(),
            header_row=self.header_row.value() if self.has_header.isChecked() else None,
            units_row=self.units_row.value() if self.has_units.isChecked() else None,
            comment_prefix=self.comment.text().strip() or None,
            skip_footer=self.skip_footer.value(),
            column_names=tuple(names) or None,
            quotechar=self._quotechar,
            parse_dates=parse_dates,
            combine_date_time=combine,
        )

    def set_options(self, o: ImportOptions) -> None:
        self._loading = True
        try:
            self.encoding.setCurrentText(o.encoding)
            if self.delimiter.findData(o.delimiter) < 0:  # e.g. "|" from a preset
                self.delimiter.addItem(repr(o.delimiter), o.delimiter)
            self.delimiter.setCurrentIndex(self.delimiter.findData(o.delimiter))
            self.decimal.setCurrentIndex(self.decimal.findData(o.decimal))
            self.skip_rows.setValue(o.skip_rows)
            self.has_header.setChecked(o.header_row is not None)
            self.header_row.setValue(o.header_row or 1)
            self.header_row.setEnabled(o.header_row is not None)
            self.has_units.setChecked(o.units_row is not None)
            self.units_row.setValue(o.units_row or (o.header_row or 1) + 1)
            self.units_row.setEnabled(o.units_row is not None)
            self.comment.setText(o.comment_prefix or "")
            self.skip_footer.setValue(o.skip_footer)
            self.names.setPlainText("\n".join(o.column_names or ()))
            if o.parse_dates or o.combine_date_time:
                self._dates = (o.parse_dates, o.combine_date_time)
            self.convert_dates.setChecked(bool(o.parse_dates or o.combine_date_time))
            self._quotechar = o.quotechar
            self._update_dates_label()
        finally:
            self._loading = False
        self._show_raw()

    def _update_dates_label(self) -> None:
        parse, combine = self._dates
        parts = []
        if combine:
            parts.append(f"{combine[0]} + {combine[1]} -> Datetime, Elapsed (s)")
        if parse:
            parts.append(", ".join(parse))
        self.convert_dates.setText(
            "Convert date/time columns" + (f" ({'; '.join(parts)})" if parts else " (none found)")
        )
        self.convert_dates.setEnabled(bool(parts))

    # ------------------------------------------------------------ live preview

    def changed(self, *_args) -> None:
        if getattr(self, "_loading", False):
            return
        self.header_row.setEnabled(self.has_header.isChecked())
        self.units_row.setEnabled(self.has_units.isChecked())
        self._timer.start()

    def refresh_preview(self) -> None:
        """Re-read the file with the options in the dialog and show the result."""
        self._timer.stop()
        try:
            d = self.ctl.preview(self.options())
        except LoadError as e:
            self.last_preview, self.error = None, str(e)
            self.model.set_frame(self.model.frame().iloc[0:0])
            self.messages.setText(f"<b style='color:#b00020'>Cannot read the file:</b> {e}")
            self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
            return
        self.last_preview, self.error = d, None
        cols = d.columns()
        self._fill_column_list(cols)
        self.model.set_frame(d.data[cols].head(PREVIEW_ROWS), header_labels(d, cols))
        self.table.resizeColumnsToContents()
        hidden = len(d.data.columns) - len(cols)
        text = f"{len(d.data):,} rows, {len(cols)} columns"
        if hidden:
            text += f" ({hidden} empty columns hidden)"
        if d.meta.derived_columns:
            text += f". Added: {', '.join(d.meta.derived_columns)}"
        msgs = [text + "."]
        msgs += [f"<span style='color:#a15c00'>⚠ {w}</span>" for w in d.meta.warnings]
        self.messages.setText("<br>".join(msgs))
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(True)

    def _fill_column_list(self, cols: list[str]) -> None:
        self.column_list.blockSignals(True)
        self.column_list.clear()
        for c in cols:
            item = QListWidgetItem(c)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            hidden = c in self._hidden
            item.setCheckState(Qt.CheckState.Unchecked if hidden else Qt.CheckState.Checked)
            self.column_list.addItem(item)
        self.column_list.blockSignals(False)

    def _column_toggled(self, item: QListWidgetItem) -> None:
        if item.checkState() == Qt.CheckState.Checked:
            self._hidden.discard(item.text())
        else:
            self._hidden.add(item.text())

    def hidden_columns(self) -> tuple[str, ...]:
        """Columns unticked in "Columns to show" that exist with the current settings."""
        if self.last_preview is None:
            return tuple(sorted(self._hidden))
        return tuple(c for c in self.last_preview.data.columns if c in self._hidden)

    def set_hidden_columns(self, hidden) -> None:
        self._hidden = set(hidden)
        if self.last_preview is not None:
            self._fill_column_list(self.last_preview.columns())

    def _show_raw(self) -> None:
        if self.ctl.path is None:
            return
        try:
            with open(self.ctl.path, "rb") as f:
                raw = b"".join(f.readline() for _ in range(RAW_LINES))
            enc = self.encoding.currentText().strip() or "utf-8"
            text = raw.decode(enc, errors="replace")
        except (OSError, LookupError) as e:
            self.raw.setPlainText(f"Cannot show the file: {e}")
            return
        lines = text.splitlines()
        self.raw.setPlainText("\n".join(f"{i:>5} │ {ln}" for i, ln in enumerate(lines, 1)))

    def _show_detected(self) -> None:
        r = self.ctl.report
        if r is None:
            self.detected_label.setText("Nothing was detected (options come from a preset).")
            return
        lines = [
            f"Encoding: {r.encoding}",
            f"Delimiter: {DELIMITER_LABELS.get(r.delimiter, repr(r.delimiter))}",
            f"Decimal separator: {r.decimal!r}",
            f"Skipped lines at the top: {r.skip_rows}",
            f"Header row: {r.header_row or 'none'}",
            f"Units row: {r.units_row or 'none'}",
            f"Columns: {r.n_columns}",
        ]
        lines += r.notes
        if self.ctl.preset_name:
            lines.append(f"Preset {self.ctl.preset_name!r} was applied on top of this.")
        self.detected_label.setText("\n".join(lines))

    # ------------------------------------------------------------ actions

    def reset_to_detected(self) -> None:
        if self.ctl.detected is not None:
            self.set_options(self.ctl.detected)
            self.refresh_preview()

    def _fill_presets(self) -> None:
        self.presets.clear()
        for p in self.ctl.preset_list():
            self.presets.addItem(f"{p.name}  ({p.pattern})", p.name)
        has = self.presets.count() > 0
        self.apply_preset_btn.setEnabled(has)
        self.delete_preset_btn.setEnabled(has)
        self.save_preset_btn.setEnabled(self.ctl.presets is not None)

    def apply_selected_preset(self) -> None:
        name = self.presets.currentData()
        for p in self.ctl.preset_list():
            if p.name == name:
                self.set_options(p.options)
                self.set_hidden_columns(p.hidden_columns)
                self.remember_pattern.setText(p.pattern)
                self.refresh_preview()
                return

    def ask_save_preset(self) -> None:
        name, ok = QInputDialog.getText(self, "Save preset", "Preset name:")
        if not ok or not name.strip():
            return
        pattern, ok = QInputDialog.getText(
            self,
            "Save preset",
            "Use for file names matching (e.g. *.xy, S*_H*.csv):",
            text=self.ctl.default_pattern(),
        )
        if ok:
            self.save_preset(name, pattern)

    def save_preset(self, name: str, pattern: str) -> None:
        try:
            self.ctl.save_preset(
                name,
                pattern,
                self.options(),
                self.hidden_columns(),
                remember=self.remember.isChecked(),
            )
        except (ValueError, OSError) as e:
            self.messages.setText(f"<b style='color:#b00020'>Preset not saved:</b> {e}")
            return
        self._fill_presets()
        self.presets.setCurrentIndex(self.presets.findData(name.strip()))

    def delete_selected_preset(self) -> None:
        name = self.presets.currentData()
        if name:
            self.ctl.delete_preset(name)
            self._fill_presets()
