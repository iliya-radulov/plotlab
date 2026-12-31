"""Full-size real files from data/ (local only, not in the repository).

The files are found by listing the folder, so no file name appears here. Without
data/ the test is skipped.
"""

from pathlib import Path

import pyarrow.parquet as pq
import pytest

from plotlab.loaders import load_file

DATA = Path(__file__).parent.parent / "data"
SAMPLES = sorted(p for p in DATA.glob("*") if p.is_file() and not p.name.startswith("."))


def expected_rows(path: Path, d) -> int:
    """Rows counted without the loader: Parquet metadata, or the lines of the text file."""
    if path.suffix == ".parquet":
        return pq.read_metadata(path).num_rows
    o = d.meta.options
    lines = path.read_bytes().splitlines()[o.skip_rows + (o.header_row or 0) :]
    lines = lines[int(o.units_row is not None) :]
    n = sum(bool(line.strip()) for line in lines)
    return n - len(d.meta.comment_lines) - len(d.meta.footer_lines)


@pytest.mark.parametrize("path", SAMPLES, ids=[f"file{i}" for i in range(1, len(SAMPLES) + 1)])
def test_full_sample_row_count(path):
    d = load_file(path)
    assert len(d.data) == expected_rows(path, d) > 0
    assert not d.meta.warnings
