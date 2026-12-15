"""Reader for delimited text tables (.csv, .tsv, .txt, .dat, .xy, ...)."""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path

import pandas as pd

from . import sniff
from .derived import add_derived_columns
from .options import WHITESPACE, DetectionReport, ImportOptions
from .result import LoadedData, LoadError, Metadata, unit_from_name

_ISO_DATE = re.compile(
    r"^\d{4}-\d{2}(-\d{2}([T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?)?)?$"
)
_DATE_ONLY = re.compile(r"^(\d{1,2}\.\d{1,2}\.\d{4}|\d{4}-\d{2}-\d{2})$")
_TIME_ONLY = re.compile(r"^\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?$")


def detect_text_options(
    path: Path, *, delimiter_hint: str | None = None
) -> tuple[ImportOptions, DetectionReport]:
    """Detect the layout, then do a trial read to find date/time columns."""
    raw = sniff.read_bytes(path)
    opts, report = sniff.detect_options(raw, name=path.name, delimiter_hint=delimiter_hint)
    df, *_ = _read(raw, opts, path.name)
    pair = _find_date_time_pair(df)
    if pair:
        opts = opts.with_changes(combine_date_time=pair)
        report.notes.append(f"Date and time columns {pair[0]!r} + {pair[1]!r} will be combined.")
    dates = tuple(c for c in _find_iso_date_columns(df) if not pair or c not in pair)
    if dates:
        opts = opts.with_changes(parse_dates=dates)
        report.notes.append(f"Parsed as dates: {', '.join(dates)}.")
    return opts, report


def load_text(
    path: Path,
    options: ImportOptions | None = None,
    *,
    delimiter_hint: str | None = None,
) -> LoadedData:
    report = None
    if options is None:
        options, report = detect_text_options(path, delimiter_hint=delimiter_hint)
    raw = sniff.read_bytes(path)
    df, meta = _read_with_meta(raw, options, path)
    meta.detection = report
    return LoadedData(df, meta)


# ---------------------------------------------------------------- internals


def _read_with_meta(raw: bytes, opts: ImportOptions, path: Path) -> tuple[pd.DataFrame, Metadata]:
    df, units, header_lines, comment_lines, footer_lines, warnings = _read(raw, opts, path.name)
    meta = Metadata(
        source=path,
        format="text",
        units=units,
        header_lines=header_lines,
        comment_lines=comment_lines,
        footer_lines=footer_lines,
        options=opts,
        warnings=warnings,
    )
    _warn_wrong_decimal(df, opts, meta)

    for col in opts.parse_dates:
        if col not in df.columns:
            meta.warnings.append(f"Column {col!r} (parse as date) does not exist.")
            continue
        try:
            df[col] = pd.to_datetime(df[col], format="ISO8601")
        except (ValueError, TypeError) as e:
            meta.warnings.append(f"Could not parse {col!r} as dates: {e}")

    if opts.combine_date_time:
        _combine_date_time(df, meta, *opts.combine_date_time)
    add_derived_columns(df, meta)

    meta.empty_columns = [c for c in df.columns if _is_empty(df[c])]
    meta.date_columns = [c for c in df.columns if pd.api.types.is_datetime64_any_dtype(df[c])]
    if not any(pd.api.types.is_numeric_dtype(df[c]) for c in df.columns):
        meta.warnings.append(
            "No numeric columns were found. Check the delimiter and decimal separator."
        )
    return df, meta


def _read(
    raw: bytes, opts: ImportOptions, name: str
) -> tuple[pd.DataFrame, dict[str, str], list[str], list[str], list[str], list[str]]:
    problems = opts.problems()
    if problems:
        raise LoadError("Invalid import settings: " + " ".join(problems))
    warnings: list[str] = []
    lines = sniff.split_lines(sniff.decode(raw, opts.encoding, name))
    while lines and not lines[-1].strip():
        lines.pop()

    footer: list[str] = []
    if opts.skip_footer:
        footer = lines[len(lines) - opts.skip_footer :]
        lines = lines[: len(lines) - opts.skip_footer]
    header_lines = lines[: opts.skip_rows]
    rest = lines[opts.skip_rows :]

    names: list[str] = []
    unit_cells: list[str] = []
    data_from = 0
    for label, row in (("Header", opts.header_row), ("Units", opts.units_row)):
        if row is None:
            continue
        if row < 1 or row > len(rest):
            raise LoadError(
                f"{label} row {row} does not exist: after skipping {opts.skip_rows} line(s) "
                f"the file has {len(rest)} line(s)."
            )
        cells = [
            c.strip() for c in sniff.split_fields(rest[row - 1], opts.delimiter, opts.quotechar)
        ]
        if label == "Header":
            names = cells
        else:
            unit_cells = cells
        data_from = max(data_from, row)

    data_lines: list[str] = []
    comments: list[str] = []
    for ln in rest[data_from:]:
        if not ln.strip():
            continue
        if opts.comment_prefix and ln.lstrip().startswith(opts.comment_prefix):
            comments.append(ln)
            continue
        data_lines.append(ln)
    if not data_lines:
        raise LoadError(f"No data rows left in {name} with these settings ({opts.describe()}).")

    n_fields = max(len(sniff.split_fields(ln, opts.delimiter, opts.quotechar)) for ln in data_lines)
    if opts.column_names:
        names = [str(n).strip() for n in opts.column_names]
    names = _clean_names(names, max(n_fields, len(names)))
    df = _parse(data_lines, names, opts, name)

    units: dict[str, str] = {}
    if unit_cells:
        for col, u in zip(names, unit_cells, strict=False):
            if u:
                units[col] = u
        numbers = [u for u in unit_cells if sniff.is_number(u, opts.decimal)]
        if numbers:
            warnings.append(
                f"Units row {opts.units_row} contains numbers ({', '.join(numbers[:3])}"
                f"{', ...' if len(numbers) > 3 else ''}). It may be a data row: "
                "check the units row setting."
            )
    else:
        for col in names:
            u = unit_from_name(col)
            if u:
                units[col] = u
    return df, units, header_lines, comments, footer, warnings


def _parse(lines: list[str], names: list[str], opts: ImportOptions, name: str) -> pd.DataFrame:
    kwargs: dict = dict(
        header=None,
        names=names,
        decimal=opts.decimal,
        skip_blank_lines=True,
        low_memory=False,
    )
    if opts.delimiter == WHITESPACE:
        kwargs["sep"] = r"\s+"
    else:
        kwargs["sep"] = opts.delimiter
    if opts.quotechar is None:
        kwargs["quoting"] = csv.QUOTE_NONE
    else:
        kwargs["quotechar"] = opts.quotechar
    try:
        df = pd.read_csv(io.StringIO("\n".join(lines)), **kwargs)
    except (pd.errors.ParserError, ValueError) as e:
        raise LoadError(f"Could not parse the table in {name}: {e}") from None
    # strip stray spaces around text values (e.g. "°C    ")
    for col in df.columns:
        if df[col].dtype == object or pd.api.types.is_string_dtype(df[col]):
            df[col] = df[col].map(lambda v: v.strip() if isinstance(v, str) else v)
    return df


def _warn_wrong_decimal(df: pd.DataFrame, opts: ImportOptions, meta: Metadata) -> None:
    """Text columns whose values are numbers written with the other decimal separator."""
    other = "," if opts.decimal == "." else "."
    suspects = []
    for col in df.columns:
        v = _text_values(df[col])
        if v is None:
            continue
        if (
            v.map(lambda x: sniff.is_number(x, other)).all()
            and v.str.contains(re.escape(other)).any()
        ):
            suspects.append(col)
    if suspects:
        shown = ", ".join(repr(c) for c in suspects[:3])
        more = f" and {len(suspects) - 3} more" if len(suspects) > 3 else ""
        meta.warnings.append(
            f"{len(suspects)} column(s) look like numbers but were read as text ({shown}{more}). "
            f"The decimal separator is {opts.decimal!r}; try {other!r}."
        )


def _clean_names(names: list[str], n: int) -> list[str]:
    """Pad to ``n`` names; blanks become ``colN``; duplicates get ``_2``, ``_3``, ..."""
    out: list[str] = []
    for i in range(n):
        base = (names[i].strip() if i < len(names) else "") or f"col{i + 1}"
        nm, k = base, 2
        while nm in out:
            nm, k = f"{base}_{k}", k + 1
        out.append(nm)
    return out


def _is_empty(s: pd.Series) -> bool:
    if s.isna().all():
        return True
    if s.dtype == object or pd.api.types.is_string_dtype(s):
        return bool(s.dropna().map(lambda v: str(v).strip() == "").all())
    return False


def _text_values(s: pd.Series) -> pd.Series | None:
    if not (s.dtype == object or pd.api.types.is_string_dtype(s)):
        return None
    v = s.dropna().astype(str).str.strip()
    v = v[v != ""]
    return v if len(v) else None


def _find_iso_date_columns(df: pd.DataFrame) -> list[str]:
    found = []
    for col in df.columns:
        v = _text_values(df[col])
        if v is not None and v.map(lambda x: bool(_ISO_DATE.match(x))).all():
            found.append(col)
    return found


def _find_date_time_pair(df: pd.DataFrame) -> tuple[str, str] | None:
    cols = list(df.columns)
    for a, b in zip(cols, cols[1:], strict=False):
        va, vb = _text_values(df[a]), _text_values(df[b])
        if va is None or vb is None:
            continue
        if (
            va.map(lambda x: bool(_DATE_ONLY.match(x))).all()
            and vb.map(lambda x: bool(_TIME_ONLY.match(x))).all()
        ):
            return a, b
    return None


def _combine_date_time(df: pd.DataFrame, meta: Metadata, date_col: str, time_col: str) -> None:
    missing = [c for c in (date_col, time_col) if c not in df.columns]
    if missing:
        meta.warnings.append(f"Cannot combine date and time: missing column(s) {missing}.")
        return
    text = df[date_col].astype(str).str.strip() + " " + df[time_col].astype(str).str.strip()
    first = text.dropna().iloc[0] if text.notna().any() else ""
    day_first = bool(re.match(r"^\d{1,2}\.\d{1,2}\.\d{4} ", first))  # dd.mm.yyyy
    try:
        if day_first:
            dt = pd.to_datetime(text, format="mixed", dayfirst=True)
        else:
            dt = pd.to_datetime(text, format="ISO8601")
    except (ValueError, TypeError) as e:
        meta.warnings.append(f"Could not combine {date_col!r} and {time_col!r}: {e}")
        return
    name_dt = _unique_name(df, "Datetime")
    pos = df.columns.get_loc(time_col) + 1
    df.insert(pos, name_dt, dt)
    name_el = _unique_name(df, "Elapsed (s)")
    df.insert(pos + 1, name_el, (dt - dt.dropna().iloc[0]).dt.total_seconds())
    meta.units[name_el] = "s"
    meta.derived_columns += [name_dt, name_el]


def _unique_name(df: pd.DataFrame, name: str) -> str:
    out, k = name, 2
    while out in df.columns:
        out, k = f"{name}_{k}", k + 1
    return out
