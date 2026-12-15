"""Import options for text files.

Every text import is driven by an explicit :class:`ImportOptions`. Auto-detection
(:func:`plotlab.loaders.sniff.detect_options`) only fills in default values; the
caller (later: the "Import settings" dialog) may override any field and re-read.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields, replace
from typing import Any

# Special delimiter value meaning "one or more spaces/tabs".
WHITESPACE = "whitespace"

DELIMITER_LABELS = {
    ",": "comma",
    ";": "semicolon",
    "\t": "tab",
    WHITESPACE: "any whitespace",
}


@dataclass(frozen=True)
class ImportOptions:
    """How to read a delimited text file.

    Row numbers (``header_row``, ``units_row``) are 1-based and counted *after*
    the first ``skip_rows`` lines have been removed. Data starts on the line after
    the larger of the two. ``None`` means "this file has no such row".
    """

    encoding: str = "utf-8"
    delimiter: str = ","  # ",", ";", "\t", or WHITESPACE
    decimal: str = "."  # "." or ","
    skip_rows: int = 0  # lines dropped from the top (kept in metadata.header_lines)
    header_row: int | None = 1  # None -> columns are named col1, col2, ...
    units_row: int | None = None
    comment_prefix: str | None = None  # data lines starting with this are dropped
    skip_footer: int = 0  # lines dropped from the end (blank trailing lines never count)
    column_names: tuple[str, ...] | None = None  # override names from the header row
    quotechar: str | None = '"'  # None disables quoting entirely
    # Columns converted to datetime in place (ISO-like text such as "2001-01").
    parse_dates: tuple[str, ...] = ()
    # (date column, time column): adds "Datetime" and "Elapsed (s)" columns.
    combine_date_time: tuple[str, str] | None = None

    def with_changes(self, **changes: Any) -> ImportOptions:
        return replace(self, **changes)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        for key in ("column_names", "parse_dates", "combine_date_time"):
            if d[key] is not None:
                d[key] = list(d[key])
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> ImportOptions:
        known = {f.name for f in fields(cls)}
        unknown = set(d) - known
        if unknown:
            raise ValueError(f"Unknown import option(s): {', '.join(sorted(unknown))}")
        d = dict(d)
        for key in ("column_names", "parse_dates", "combine_date_time"):
            if d.get(key) is not None:
                d[key] = tuple(d[key])
        return cls(**d)

    def describe(self) -> str:
        """One-line human summary, for status bars and reports."""
        parts = [
            f"encoding={self.encoding}",
            f"delimiter={DELIMITER_LABELS.get(self.delimiter, repr(self.delimiter))}",
            f"decimal={self.decimal!r}",
            f"skip_rows={self.skip_rows}",
            f"header_row={self.header_row}",
            f"units_row={self.units_row}",
        ]
        if self.comment_prefix:
            parts.append(f"comment={self.comment_prefix!r}")
        if self.skip_footer:
            parts.append(f"skip_footer={self.skip_footer}")
        return ", ".join(parts)


@dataclass
class DetectionReport:
    """What auto-detection found, so the UI can show it instead of hiding it."""

    encoding: str = ""
    delimiter: str = ""
    decimal: str = "."
    skip_rows: int = 0
    header_row: int | None = None
    units_row: int | None = None
    n_columns: int = 0
    notes: list[str] = field(default_factory=list)
