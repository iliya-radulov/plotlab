"""Derived columns added after a text table is read.

Each rule looks for one known source column and, if it is there and its values
make sense, inserts a new column right after it. The source column is kept.

* ``P.Zeit`` (SPS process time, ``hh:mm:ss``) -> ``Process time (s)``
* ``Time Stamp (sec)`` (PPMS, seconds since an arbitrary epoch) -> ``Relative time (s)``,
  the time since the first row.

Combining ``Datum`` + ``Zeit`` is an import option (``combine_date_time``) and is
done in :mod:`plotlab.loaders.text`.
"""

from __future__ import annotations

import re

import pandas as pd

from .result import Metadata

_DURATION = re.compile(r"^\d+:\d{2}:\d{2}(\.\d+)?$")

PROCESS_TIME_SOURCE = "P.Zeit"
PROCESS_TIME_NAME = "Process time (s)"
TIME_STAMP_SOURCE = "Time Stamp (sec)"
RELATIVE_TIME_NAME = "Relative time (s)"


def add_derived_columns(df: pd.DataFrame, meta: Metadata) -> None:
    _process_time(df, meta)
    _relative_time(df, meta)


def _process_time(df: pd.DataFrame, meta: Metadata) -> None:
    src = PROCESS_TIME_SOURCE
    if src not in df.columns or PROCESS_TIME_NAME in df.columns:
        return
    text = df[src].dropna().astype(str).str.strip()
    text = text[text != ""]
    if text.empty or not text.map(lambda v: bool(_DURATION.match(v))).all():
        meta.warnings.append(
            f"{src!r} is not in hh:mm:ss form; {PROCESS_TIME_NAME!r} was not added."
        )
        return
    seconds = pd.to_timedelta(df[src].astype("string").str.strip(), errors="coerce")
    _insert_after(df, src, PROCESS_TIME_NAME, seconds.dt.total_seconds())
    meta.units[PROCESS_TIME_NAME] = "s"
    meta.derived_columns.append(PROCESS_TIME_NAME)


def _relative_time(df: pd.DataFrame, meta: Metadata) -> None:
    src = TIME_STAMP_SOURCE
    if src not in df.columns or RELATIVE_TIME_NAME in df.columns:
        return
    values = df[src]
    if not pd.api.types.is_numeric_dtype(values) or values.dropna().empty:
        return
    _insert_after(df, src, RELATIVE_TIME_NAME, values - values.dropna().iloc[0])
    meta.units[RELATIVE_TIME_NAME] = "s"
    meta.derived_columns.append(RELATIVE_TIME_NAME)


def _insert_after(df: pd.DataFrame, after: str, name: str, values: pd.Series) -> None:
    df.insert(df.columns.get_loc(after) + 1, name, values)
