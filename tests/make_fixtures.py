"""Regenerate tests/fixtures/ from the real samples in data/.

Text samples are cut to their header lines plus 50 data rows, byte for byte
(same encoding, same line endings, trailing blank line kept). Parquet samples
are cut to 50 rows with the index kept. Run from the project folder:

    python tests/make_fixtures.py
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from plotlab.loaders import detect_options, is_text_format

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
FIXTURES = ROOT / "tests" / "fixtures"
N_ROWS = 50


def cut_text(src: Path, dst: Path) -> None:
    opts, _ = detect_options(src)
    keep = opts.skip_rows + max(opts.header_row or 0, opts.units_row or 0) + N_ROWS
    lines = src.read_bytes().splitlines(keepends=True)
    out = lines[:keep]
    if lines[-1].strip() == b"" and out[-1] is not lines[-1]:
        out.append(lines[-1])  # keep a trailing blank line, as in the original
    dst.write_bytes(b"".join(out))


def main() -> None:
    FIXTURES.mkdir(exist_ok=True)
    for src in sorted(DATA.iterdir()):
        if not src.is_file():
            continue
        dst = FIXTURES / src.name
        if is_text_format(src):
            cut_text(src, dst)
        else:
            pd.read_parquet(src).head(N_ROWS).to_parquet(dst)
        print(f"{src.name} -> {dst.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
