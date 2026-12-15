"""Full-size real samples from data/ (skipped if data/ is not there)."""

from pathlib import Path

import pytest

from plotlab.loaders import load_file

DATA = Path(__file__).parent.parent / "data"

EXPECTED_ROWS = {
    "xrd_pattern.xy": 50,
    "two_columns_tab.dat": 19,
    "ppms_loop.dat": 50,
    "ppms_loop_header.dat": 50,
    "ppms_loop_blank_line.dat": 50,
    "xrd_stepscan.dat": 50,
    "daily_scores.csv": 50,
    "sps_log_2.CSV": 50,
    "sps_log.csv": 50,
    "monthly_counts.csv": 50,
    "hourly_prices.parquet": 50,
    "daily_prices.parquet": 50,
    "daily_weather.parquet": 50,
}


@pytest.mark.parametrize("name, rows", EXPECTED_ROWS.items())
def test_full_sample_row_count(name, rows):
    path = DATA / name
    if not path.exists():
        pytest.skip(f"{name} not in data/")
    d = load_file(path)
    assert len(d.data) == rows
    assert not d.meta.warnings
