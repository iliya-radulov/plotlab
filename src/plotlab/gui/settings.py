"""Remembered settings (QSettings): folders, export dialog values, window layout.

The real settings live where Qt keeps them for organisation and application
"PlotLab". Tests (and anyone else) can point PlotLab at a file instead with the
environment variable ``PLOTLAB_SETTINGS_FILE`` or by passing a path.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from PySide6.QtCore import QByteArray, QSettings

ORGANISATION = APPLICATION = "PlotLab"
ENV_FILE = "PLOTLAB_SETTINGS_FILE"

FOLDERS = ("data", "session", "export")


class AppSettings:
    def __init__(self, path: str | Path | None = None):
        path = path or os.environ.get(ENV_FILE)
        if path:
            self.qs = QSettings(str(path), QSettings.Format.IniFormat)
        else:
            self.qs = QSettings(ORGANISATION, APPLICATION)

    @property
    def location(self) -> str:
        return self.qs.fileName()

    # folders
    def folder(self, kind: str) -> str:
        value = self.qs.value(f"folders/{kind}", "", str)
        return value if value and Path(value).is_dir() else str(Path.home())

    def set_folder(self, kind: str, folder: str | Path) -> None:
        self.qs.setValue(f"folders/{kind}", str(folder))

    # small JSON values (export dialog options)
    def get_json(self, key: str) -> dict:
        try:
            value = json.loads(self.qs.value(key, "{}", str) or "{}")
        except (TypeError, ValueError):
            return {}
        return value if isinstance(value, dict) else {}

    def set_json(self, key: str, value: dict) -> None:
        self.qs.setValue(key, json.dumps(value))

    # window layout
    def get_bytes(self, key: str) -> QByteArray | None:
        value = self.qs.value(key)
        return value if isinstance(value, QByteArray) and not value.isEmpty() else None

    def set_bytes(self, key: str, value: QByteArray) -> None:
        self.qs.setValue(key, value)

    def reset(self) -> None:
        self.qs.clear()
        self.qs.sync()

    def sync(self) -> None:
        self.qs.sync()
