"""A read-only Qt table model for showing the first rows of a DataFrame."""

from __future__ import annotations

import pandas as pd
from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt


class DataFrameModel(QAbstractTableModel):
    def __init__(self, df: pd.DataFrame | None = None, headers: list[str] | None = None):
        super().__init__()
        self._df = pd.DataFrame()
        self._headers: list[str] = []
        self.set_frame(df if df is not None else pd.DataFrame(), headers)

    def set_frame(self, df: pd.DataFrame, headers: list[str] | None = None) -> None:
        self.beginResetModel()
        self._df = df
        self._headers = headers if headers is not None else [str(c) for c in df.columns]
        self.endResetModel()

    def frame(self) -> pd.DataFrame:
        return self._df

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802, B008
        return 0 if parent.isValid() else len(self._df)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802, B008
        return 0 if parent.isValid() else len(self._df.columns)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or role != Qt.ItemDataRole.DisplayRole:
            return None
        value = self._df.iat[index.row(), index.column()]
        if value is None or (not isinstance(value, str) and pd.isna(value)):
            return ""
        return str(value)

    def headerData(self, section: int, orientation, role: int = Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal:
            return self._headers[section] if section < len(self._headers) else None
        return str(section + 1)
