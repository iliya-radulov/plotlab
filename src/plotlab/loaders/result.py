"""The object every loader returns: a DataFrame plus metadata."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from .options import DetectionReport, ImportOptions

_UNIT_IN_NAME = re.compile(r"^(?P<name>.*?)\s*[\(\[](?P<unit>[^()\[\]]*)[\)\]]\s*$")


class LoadError(Exception):
    """A file could not be loaded. The message is meant to be shown to the user."""


@dataclass
class Metadata:
    source: Path
    format: str  # "text" or "parquet"
    units: dict[str, str] = field(default_factory=dict)  # column -> unit
    header_lines: list[str] = field(default_factory=list)  # lines skipped at the top
    comment_lines: list[str] = field(default_factory=list)  # data lines dropped as comments
    footer_lines: list[str] = field(default_factory=list)
    empty_columns: list[str] = field(default_factory=list)  # all values missing
    date_columns: list[str] = field(default_factory=list)  # datetime dtype after loading
    derived_columns: list[str] = field(default_factory=list)  # added by plotlab, not in file
    options: ImportOptions | None = None  # options actually used (text files)
    detection: DetectionReport | None = None  # what auto-detection found (if it ran)
    warnings: list[str] = field(default_factory=list)


@dataclass
class LoadedData:
    data: pd.DataFrame
    meta: Metadata

    def columns(self, show_empty: bool = False) -> list[str]:
        """Column names, with completely empty columns hidden unless asked for."""
        if show_empty:
            return list(self.data.columns)
        hidden = set(self.meta.empty_columns)
        return [c for c in self.data.columns if c not in hidden]

    def view(self, show_empty: bool = False) -> pd.DataFrame:
        return self.data[self.columns(show_empty)]

    def unit(self, column: str) -> str | None:
        return self.meta.units.get(column) or None

    def axis_label(self, column: str) -> str:
        """``Moment (emu)``; does not repeat a unit that is already in the name."""
        unit = self.unit(column)
        if not unit:
            return column
        m = _UNIT_IN_NAME.match(column)
        if m and m.group("unit").strip() == unit:
            return column
        return f"{column} ({unit})"


def unit_from_name(name: str) -> str | None:
    """Unit written in brackets at the end of a column name: ``Moment (emu)`` -> ``emu``."""
    m = _UNIT_IN_NAME.match(name)
    if not m:
        return None
    unit = m.group("unit").strip()
    return unit or None
