"""The "Datasets" list: the files in the plot, their order, look and the active one."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QColorDialog,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QVBoxLayout,
)

from plotlab.gui.controller import LINESTYLES, MARKERS, MAX_DATASETS, PlotController


class DatasetsPanel(QGroupBox):
    """Shows ``ctl.datasets``; every change goes to the controller, then:

    * ``active_changed()`` when another dataset becomes the active one (or the list
      changed so that the tabs must show another dataset),
    * ``changed()`` when only the plot must be drawn again,
    * ``add_requested()`` for the Add button,
    * ``import_requested(index)`` for "Import settings…" (button or context menu).
    """

    def __init__(
        self,
        ctl: PlotController,
        active_changed: Callable[[], None],
        changed: Callable[[], None],
        add_requested: Callable[[], None],
        import_requested: Callable[[int], None] | None = None,
    ):
        super().__init__("Datasets (files in the plot)")
        self.ctl = ctl
        self._active_changed = active_changed
        self._changed = changed
        self._updating = False

        self.list = QListWidget()
        self.list.setMaximumHeight(130)
        self.list.setToolTip("Tick to show; select to edit it in the tabs (the active dataset).")
        self.add_btn = QPushButton("Add file…")
        self.remove_btn = QPushButton("Remove")
        self.import_btn = QPushButton("Import settings…")
        self.import_btn.setToolTip("Import settings of the selected file (also: right-click)")
        self._import_requested = import_requested
        self.up_btn = QPushButton("▲")
        self.down_btn = QPushButton("▼")
        for b in (self.up_btn, self.down_btn):
            b.setMaximumWidth(36)
        self.up_btn.setToolTip("Move up (drawn earlier, listed first in the legend)")
        self.down_btn.setToolTip("Move down")
        self.label_edit = QLineEdit(placeholderText="file name")
        self.color_btn = QPushButton()
        self.color_btn.setToolTip("Colour of this dataset")
        self.linestyle = QComboBox()
        for name, value in LINESTYLES.items():
            self.linestyle.addItem(name, value)
        self.marker = QComboBox()
        for name, value in MARKERS.items():
            self.marker.addItem(name, value)
        self.y_axis = QComboBox()
        self.y_axis.addItem("left", "left")
        self.y_axis.addItem("right", "right")

        buttons = QHBoxLayout()
        for b in (self.add_btn, self.remove_btn, self.up_btn, self.down_btn):
            buttons.addWidget(b)
        form = QFormLayout()
        form.addRow("Label", self.label_edit)
        style = QHBoxLayout()
        style.addWidget(self.color_btn)
        style.addWidget(self.linestyle)
        style.addWidget(self.marker)
        form.addRow("Look", style)
        form.addRow("Y axis", self.y_axis)
        lay = QVBoxLayout(self)
        lay.addWidget(self.list)
        lay.addLayout(buttons)
        lay.addWidget(self.import_btn)
        lay.addLayout(form)

        self.list.currentRowChanged.connect(self._on_select)
        self.list.itemChanged.connect(self._on_item)
        self.add_btn.clicked.connect(add_requested)
        self.remove_btn.clicked.connect(self.remove_active)
        self.import_btn.clicked.connect(lambda: self.request_import(self.ctl.active_index))
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._context_menu)
        self.up_btn.clicked.connect(lambda: self.move_active(-1))
        self.down_btn.clicked.connect(lambda: self.move_active(1))
        self.label_edit.editingFinished.connect(self._on_label)
        self.color_btn.clicked.connect(self._on_color)
        self.linestyle.currentIndexChanged.connect(lambda _i: self._on_style())
        self.marker.currentIndexChanged.connect(lambda _i: self._on_style())
        self.y_axis.currentIndexChanged.connect(lambda _i: self._on_style())
        self.refresh()

    def request_import(self, index: int) -> None:
        if self._import_requested is not None and 0 <= index < len(self.ctl.loaded_datasets):
            self._import_requested(index)

    def context_actions(self, index: int) -> QMenu:
        """The right-click menu of a dataset."""
        menu = QMenu(self)
        ds = self.ctl.loaded_datasets[index]
        a = menu.addAction("Import settings…")
        a.setEnabled(ds.is_text and self._import_requested is not None)
        a.triggered.connect(lambda: self.request_import(index))
        menu.addAction("Remove").triggered.connect(lambda: self._remove_at(index))
        return menu

    def _context_menu(self, pos) -> None:
        index = self.list.indexAt(pos).row()
        if index < 0:
            return
        self.context_actions(index).exec(self.list.viewport().mapToGlobal(pos))

    def _remove_at(self, index: int) -> None:
        self.list.setCurrentRow(index)
        self.remove_active()

    # ------------------------------------------------------------ state -> widgets

    def refresh(self) -> None:
        self._updating = True
        try:
            ctl = self.ctl
            datasets = ctl.loaded_datasets
            self.list.clear()
            for ds in datasets:
                item = QListWidgetItem(ds.label_text)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked if ds.visible else Qt.CheckState.Unchecked)
                item.setIcon(_swatch(ctl.color_of(ds) if len(datasets) > 1 or ds.color else None))
                if ds.y_axis == "right":
                    item.setText(f"{ds.label_text}   (right axis)")
                self.list.addItem(item)
            if datasets:
                self.list.setCurrentRow(ctl.active_index)
            ds = ctl.active
            has = ds.loaded is not None
            for w in (
                self.remove_btn,
                self.import_btn,
                self.label_edit,
                self.color_btn,
                self.linestyle,
                self.marker,
                self.y_axis,
            ):
                w.setEnabled(has)
            self.import_btn.setEnabled(has and ds.is_text)
            self.up_btn.setEnabled(has and ctl.active_index > 0)
            self.down_btn.setEnabled(has and ctl.active_index < len(datasets) - 1)
            self.add_btn.setEnabled(len(datasets) < MAX_DATASETS)
            self.label_edit.setText(ds.name)
            self.label_edit.setPlaceholderText(ds.path.name if ds.path else "file name")
            color = ctl.color_of(ds) if len(datasets) > 1 or ds.color else None
            self.color_btn.setIcon(_swatch(color))
            self.color_btn.setText("colour" if color else "auto colour")
            self.linestyle.setCurrentIndex(max(0, self.linestyle.findData(ds.linestyle)))
            self.marker.setCurrentIndex(max(0, self.marker.findData(ds.marker)))
            self.y_axis.setCurrentIndex(max(0, self.y_axis.findData(ds.y_axis)))
        finally:
            self._updating = False

    # ------------------------------------------------------------ widgets -> controller

    def _on_select(self, row: int) -> None:
        if self._updating or row < 0 or row == self.ctl.active_index:
            return
        self.ctl.set_active(row)
        self.refresh()
        self._active_changed()

    def _on_item(self, item: QListWidgetItem) -> None:
        if self._updating:
            return
        row = self.list.row(item)
        self.ctl.set_display(row, visible=item.checkState() == Qt.CheckState.Checked)
        self._changed()

    def _on_label(self) -> None:
        if self._updating or self.ctl.active.loaded is None:
            return
        try:
            self.ctl.set_display(self.ctl.active_index, name=self.label_edit.text())
        except ValueError:
            pass
        self.refresh()
        self._changed()

    def _on_style(self) -> None:
        if self._updating or self.ctl.active.loaded is None:
            return
        self.ctl.set_display(
            self.ctl.active_index,
            linestyle=self.linestyle.currentData(),
            marker=self.marker.currentData(),
            y_axis=self.y_axis.currentData(),
        )
        self.refresh()
        self._changed()

    def _on_color(self) -> None:
        if self.ctl.active.loaded is None:
            return
        color = self.ask_color(self.ctl.color_of(self.ctl.active))
        if color is None:
            return
        self.ctl.set_display(self.ctl.active_index, color=color)
        self.refresh()
        self._changed()

    def ask_color(self, current: str) -> str | None:
        """A colour as #rrggbb, or None if cancelled (tests replace this)."""
        c = QColorDialog.getColor(QColor(current), self, "Colour of the dataset")
        return c.name() if c.isValid() else None

    def remove_active(self) -> None:
        if self.ctl.active.loaded is None:
            return
        self.ctl.remove_dataset(self.ctl.active_index)
        self.refresh()
        self._active_changed()

    def move_active(self, delta: int) -> None:
        if self.ctl.active.loaded is None:
            return
        self.ctl.move_dataset(self.ctl.active_index, delta)
        self.refresh()
        self._changed()


def _swatch(color: str | None) -> QIcon:
    pm = QPixmap(14, 14)
    pm.fill(QColor(color) if color else QColor(0, 0, 0, 0))
    return QIcon(pm)
