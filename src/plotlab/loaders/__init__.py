"""Data layer: load a file into a DataFrame plus metadata.

Typical use::

    from plotlab.loaders import load_file, detect_options

    opts, report = detect_options("tests/fixtures/sps_log.csv")   # what auto-detection thinks
    opts = opts.with_changes(skip_rows=0)                   # override anything
    loaded = load_file("tests/fixtures/sps_log.csv", opts)
    loaded.data                     # pandas DataFrame
    loaded.meta.units               # {"AV Force": "kN", ...}
    loaded.axis_label("AV Force")   # "AV Force (kN)"

Loaders are chosen by file extension (``LOADERS``); every other extension is
read as a delimited text table whose layout is sniffed from the content.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pandas as pd

from .options import DELIMITER_LABELS, WHITESPACE, DetectionReport, ImportOptions
from .parquet import load_parquet
from .presets import ImportPreset, PresetStore
from .result import LoadedData, LoadError, Metadata
from .text import detect_text_options, load_text

__all__ = [
    "WHITESPACE",
    "DetectionReport",
    "ImportOptions",
    "ImportPreset",
    "LoadError",
    "LoadedData",
    "Metadata",
    "PresetStore",
    "LOADERS",
    "detect_options",
    "is_text_format",
    "load",
    "load_file",
    "register_loader",
]

# Binary formats with their own loader. Text files are not listed here.
LOADERS: dict[str, Callable[[Path], LoadedData]] = {
    ".parquet": load_parquet,
    ".pq": load_parquet,
}

# Text extensions whose delimiter is fixed by convention.
DELIMITER_BY_EXTENSION: dict[str, str] = {
    ".xy": WHITESPACE,
    ".tsv": "\t",
}


def register_loader(extension: str, func: Callable[[Path], LoadedData]) -> None:
    LOADERS[extension.lower()] = func


def is_text_format(path: str | Path) -> bool:
    """True if the file is read through ImportOptions (and the import dialog applies)."""
    return Path(path).suffix.lower() not in LOADERS


def detect_options(path: str | Path) -> tuple[ImportOptions, DetectionReport]:
    """Auto-detected import options for a text file (raises LoadError for binary formats)."""
    path = Path(path)
    if not is_text_format(path):
        raise LoadError(f"{path.name} is not a text file; it has no import options.")
    return detect_text_options(path, delimiter_hint=DELIMITER_BY_EXTENSION.get(path.suffix.lower()))


def load_file(path: str | Path, options: ImportOptions | None = None) -> LoadedData:
    """Load any supported file. ``options`` applies to text files only; ``None`` = detect."""
    path = Path(path)
    loader = LOADERS.get(path.suffix.lower())
    if loader is not None:
        loaded = loader(path)
    else:
        hint = DELIMITER_BY_EXTENSION.get(path.suffix.lower())
        loaded = load_text(path, options, delimiter_hint=hint)
    _check_result(loaded)
    return loaded


def _check_result(loaded: LoadedData) -> None:
    """Warnings that apply to every format."""
    if loaded.data.shape[1] == 1:
        hint = ""
        if loaded.meta.options is not None:
            label = DELIMITER_LABELS.get(loaded.meta.options.delimiter)
            hint = f" (delimiter: {label or repr(loaded.meta.options.delimiter)})"
        loaded.meta.warnings.append(
            f"The file was read as a single column{hint}. Check the delimiter in the "
            "import settings."
        )


def load(path: str | Path, options: ImportOptions | None = None) -> pd.DataFrame:
    """Shortcut: just the DataFrame. Use :func:`load_file` to get units and other metadata."""
    return load_file(path, options).data
