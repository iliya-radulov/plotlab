"""Line-based detection of the layout of a delimited text file.

Nothing here reads the file into a DataFrame. The result is an
:class:`ImportOptions` plus a :class:`DetectionReport` that says what was found,
so the user can see it and override it.

The rules, in order:

1. Encoding: UTF-8 (a BOM selects ``utf-8-sig``); if that fails, ISO-8859-1.
2. Delimiter: look at the last half of the last 200 non-blank lines (usually
   data). A candidate (``;``, tab, ``,``, whitespace) is valid if it splits at
   least 60 % of those lines into the same number (> 1) of fields. The first valid candidate in that
   order wins, except that comma loses to whitespace when most comma-separated
   fields contain numbers separated by spaces (``1,5 2,3`` style files).
3. Decimal comma: if the delimiter is not a comma and numbers such as ``250,0``
   or ``5,00E-2`` outnumber numbers such as ``250.0``.
4. Data start: the first line from which five consecutive lines are "data-like"
   (the usual number of fields, at least one value, and values are at least half
   of the non-empty cells; a value is a number, a date or a time of day).
5. Header row: the line just before the data, if it has the same number of
   fields and contains no values. If the line before *that* also qualifies and
   has shorter cells, the two are taken as header row + units row.
6. Everything above the header (or the data, if there is no header) is skipped
   and kept as header text. Non-data lines at the end are counted as a footer.
   Non-data lines inside the data that share a prefix such as ``#`` set the
   comment prefix.
"""

from __future__ import annotations

import csv
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from .options import WHITESPACE, DetectionReport, ImportOptions
from .result import LoadError

DELIMITER_PRIORITY = (";", "\t", ",", WHITESPACE)
COMMENT_PREFIXES = ("#", "%", ";", "!", "//")
SAMPLE_LINES = 200
RUN_LENGTH = 5
MIN_CONSISTENCY = 0.6

_NUM_DOT = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$")
_NUM_COMMA = re.compile(r"^[+-]?(\d+,?\d*|,\d+)([eE][+-]?\d+)?$")
_NUM_SPECIAL = re.compile(r"^[+-]?(nan|inf|infinity)$", re.IGNORECASE)
_DATE_OR_TIME = re.compile(
    r"^(\d{4}-\d{2}(-\d{2})?([T ]\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?)?"
    r"|\d{1,2}[./]\d{1,2}[./]\d{4}|\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?)$"
)
_SPACED_NUMBERS = re.compile(r"\d\s+[+-]?\d")
_COMMA_DECIMAL_TOKEN = re.compile(r"^[+-]?\d*,\d+([eE][+-]?\d+)?$")
_DOT_DECIMAL_TOKEN = re.compile(r"^[+-]?\d*\.\d+([eE][+-]?\d+)?$")


# ---------------------------------------------------------------- reading text


def read_bytes(path: Path) -> bytes:
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raise LoadError(f"File not found: {path}") from None
    except IsADirectoryError:
        raise LoadError(f"This is a folder, not a file: {path}") from None
    except OSError as e:
        raise LoadError(f"Could not read {path.name}: {e.strerror or e}") from None
    if not raw.strip():
        raise LoadError(f"{path.name} is empty.")
    if b"\x00" in raw[:8192]:
        raise LoadError(
            f"{path.name} looks like a binary file, not a text table "
            "(it contains NUL bytes). Is it the right file or the right format?"
        )
    return raw


def detect_encoding(raw: bytes) -> str:
    if raw.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    try:
        raw.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        return "iso-8859-1"


def decode(raw: bytes, encoding: str, name: str = "file") -> str:
    try:
        return raw.decode(encoding)
    except UnicodeDecodeError as e:
        raise LoadError(
            f"{name} is not valid {encoding} text (byte 0x{raw[e.start]:02x} at position "
            f"{e.start}). Try the encoding ISO-8859-1 in the import settings."
        ) from None
    except LookupError:
        raise LoadError(f"Unknown encoding: {encoding!r}") from None


def split_lines(text: str) -> list[str]:
    """Split on CRLF, LF or CR, without a phantom empty line at the very end."""
    lines = re.split(r"\r\n|\r|\n", text)
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def split_fields(line: str, delimiter: str, quotechar: str | None = '"') -> list[str]:
    if delimiter == WHITESPACE:
        return line.split()
    if quotechar is None:
        return line.split(delimiter)
    return next(csv.reader([line], delimiter=delimiter, quotechar=quotechar))


def is_value(token: str, decimal: str = ".") -> bool:
    """A number, a date or a time of day: something that belongs in a data row."""
    return is_number(token, decimal) or bool(_DATE_OR_TIME.match(token.strip()))


def is_number(token: str, decimal: str = ".") -> bool:
    token = token.strip()
    if not token:
        return False
    pattern = _NUM_COMMA if decimal == "," else _NUM_DOT
    return bool(pattern.match(token) or _NUM_SPECIAL.match(token))


# ---------------------------------------------------------------- detection


@dataclass
class _LineInfo:
    n_fields: int
    n_numeric: int
    n_nonempty: int
    cells: list[str]


def _analyse(line: str, delimiter: str, decimal: str, quotechar: str | None) -> _LineInfo:
    cells = split_fields(line, delimiter, quotechar)
    nonempty = [c for c in cells if c.strip()]
    numeric = sum(is_value(c, decimal) for c in nonempty)
    return _LineInfo(len(cells), numeric, len(nonempty), cells)


def _field_count_mode(lines: Sequence[str], delimiter: str) -> tuple[int, float]:
    counts = Counter(len(split_fields(ln, delimiter)) for ln in lines)
    mode, freq = counts.most_common(1)[0]
    return mode, freq / len(lines)


def detect_delimiter(sample: Sequence[str]) -> tuple[str, int]:
    # The end of a file is usually data; the start may be a long header block.
    tail = sample[len(sample) // 2 :]
    valid: dict[str, int] = {}
    for d in DELIMITER_PRIORITY:
        mode, frac = _field_count_mode(tail, d)
        if mode > 1 and frac >= MIN_CONSISTENCY:
            valid[d] = mode
    if "," in valid and WHITESPACE in valid:
        spaced_numbers = sum(
            any(_SPACED_NUMBERS.search(f) for f in split_fields(ln, ",")) for ln in tail
        )
        if spaced_numbers > len(tail) / 2:
            del valid[","]
    for d in DELIMITER_PRIORITY:
        if d in valid:
            return d, valid[d]
    return WHITESPACE, 1


def detect_decimal(sample: Sequence[str], delimiter: str) -> str:
    if delimiter == ",":
        return "."
    comma = dot = 0
    for ln in sample:
        for tok in split_fields(ln, delimiter):
            tok = tok.strip()
            if _COMMA_DECIMAL_TOKEN.match(tok):
                comma += 1
            elif _DOT_DECIMAL_TOKEN.match(tok):
                dot += 1
    return "," if comma > dot else "."


def _is_data_like(info: _LineInfo, n_cols: int) -> bool:
    if info.n_fields != n_cols or info.n_numeric == 0:
        return False
    return info.n_numeric * 2 >= info.n_nonempty


def detect_options(
    raw: bytes,
    *,
    name: str = "file",
    delimiter_hint: str | None = None,
) -> tuple[ImportOptions, DetectionReport]:
    """Guess import options from the raw bytes of a text file."""
    report = DetectionReport()
    encoding = detect_encoding(raw)
    report.encoding = encoding
    if encoding == "iso-8859-1":
        report.notes.append("Not valid UTF-8; read as ISO-8859-1 (Latin-1).")

    lines = split_lines(decode(raw, encoding, name))
    while lines and not lines[-1].strip():
        lines.pop()
    nonblank = [i for i, ln in enumerate(lines) if ln.strip()]
    if not nonblank:
        raise LoadError(f"{name} contains only blank lines.")

    sample = [lines[i] for i in nonblank[-SAMPLE_LINES:]]
    if delimiter_hint is not None:
        delimiter = delimiter_hint
        n_cols, _ = _field_count_mode(sample, delimiter)
        report.notes.append("Delimiter set from the file extension.")
    else:
        delimiter, n_cols = detect_delimiter(sample)
    decimal = detect_decimal(sample, delimiter)
    report.delimiter, report.decimal, report.n_columns = delimiter, decimal, n_cols

    info = {i: _analyse(lines[i], delimiter, decimal, '"') for i in nonblank}
    data_like = {i: _is_data_like(info[i], n_cols) for i in nonblank}

    # 4. first run of RUN_LENGTH data-like lines (or all remaining lines, if fewer)
    # Lines starting with a comment prefix may interrupt the run.
    def commented(i: int) -> bool:
        s = lines[i].lstrip()
        return any(s.startswith(p) for p in COMMENT_PREFIXES if p != delimiter)

    data_start = None
    for k, i in enumerate(nonblank):
        if not data_like[i]:
            continue
        run = [j for j in nonblank[k:] if not commented(j)][:RUN_LENGTH]
        if all(data_like[j] for j in run):
            data_start = k
            break
    if data_start is None:
        raise LoadError(
            f"Could not find a table of numbers in {name}. "
            "Open the import settings and set the delimiter and header rows by hand."
        )

    # 5. header row and units row
    first_row = nonblank[data_start]
    header_idx = units_idx = None
    if data_start >= 1:
        prev = nonblank[data_start - 1]
        p = info[prev]
        if p.n_fields == n_cols and p.n_numeric == 0 and p.n_nonempty > 0:
            header_idx = prev
            if data_start >= 2:
                prev2 = nonblank[data_start - 2]
                q = info[prev2]
                if (
                    q.n_fields == n_cols
                    and q.n_numeric == 0
                    and q.n_nonempty > p.n_nonempty / 2
                    and _mean_len(p.cells) < _mean_len(q.cells)
                ):
                    header_idx, units_idx = prev2, prev
    top = header_idx if header_idx is not None else first_row

    # 6. comments inside the data, footer
    last_data = max(i for i in nonblank if data_like[i])
    odd = [lines[i].lstrip() for i in nonblank if first_row < i <= last_data and not data_like[i]]
    comment_prefix = None
    for prefix in COMMENT_PREFIXES:
        if prefix != delimiter and odd and all(o.startswith(prefix) for o in odd):
            comment_prefix = prefix
            break
    if odd and comment_prefix is None:
        report.notes.append(
            f"{len(odd)} line(s) inside the data do not look like data; they are read as-is."
        )
    skip_footer = len(lines) - 1 - last_data

    opts = ImportOptions(
        encoding=encoding,
        delimiter=delimiter,
        decimal=decimal,
        skip_rows=top,
        header_row=1 if header_idx is not None else None,
        units_row=(units_idx - top + 1) if units_idx is not None else None,
        comment_prefix=comment_prefix,
        skip_footer=skip_footer,
    )
    report.skip_rows = opts.skip_rows
    report.header_row = opts.header_row
    report.units_row = opts.units_row
    if header_idx is None:
        report.notes.append("No header row found; columns are named col1, col2, ...")
    return opts, report


def _mean_len(cells: Sequence[str]) -> float:
    nonempty = [c.strip() for c in cells if c.strip()]
    return sum(map(len, nonempty)) / len(nonempty) if nonempty else 0.0
