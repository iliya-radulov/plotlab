"""Reader for Parquet files."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from .result import LoadedData, LoadError, Metadata, unit_from_name


def load_parquet(path: Path) -> LoadedData:
    if not path.exists():
        raise LoadError(f"File not found: {path}")
    try:
        df = pd.read_parquet(path)
    except Exception as e:  # pyarrow raises many different types
        raise LoadError(f"Could not read {path.name} as a Parquet file: {e}") from None

    # A meaningful index (e.g. a timezone-aware datetime_utc index) becomes an
    # ordinary column so it can be selected like any other.
    idx = df.index
    if not (isinstance(idx, pd.RangeIndex) and idx.name is None):
        df = df.reset_index()
    df.columns = [str(c) for c in df.columns]

    meta = Metadata(source=path, format="parquet")
    meta.units = {c: u for c in df.columns if (u := unit_from_name(c))}
    meta.empty_columns = [c for c in df.columns if df[c].isna().all()]
    meta.date_columns = [c for c in df.columns if pd.api.types.is_datetime64_any_dtype(df[c])]
    return LoadedData(df, meta)
