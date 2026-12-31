"""One test per file format (synthetic 50-row files, see tests/make_fixtures.py)."""

import pandas as pd
import pytest

from plotlab.loaders import WHITESPACE, detect_options, load, load_file


def test_xy_two_columns_no_header(fx):
    d = load_file(fx("xrd_pattern.xy"))
    o = d.meta.options
    assert (o.delimiter, o.header_row, o.skip_rows) == (WHITESPACE, None, 0)
    assert list(d.data.columns) == ["col1", "col2"]
    assert d.data.shape == (50, 2)
    assert d.data.iloc[0].tolist() == [5.0, 816.0]
    assert d.data.dtypes.map(pd.api.types.is_float_dtype).all()


def test_tab_dat_no_header(fx):
    d = load_file(fx("two_columns_tab.dat"))
    assert d.meta.options.delimiter == "\t"
    assert list(d.data.columns) == ["col1", "col2"]
    assert d.data.shape == (19, 2)
    assert d.data.iloc[-1].tolist() == [136.0, -0.011]


def test_ppms_vsm_comma_dat(fx):
    d = load_file(fx("ppms_loop.dat"))
    o = d.meta.options
    assert (o.encoding, o.delimiter, o.decimal, o.skip_rows, o.header_row) == (
        "iso-8859-1",
        ",",
        ".",
        0,
        1,
    )
    df = d.data
    assert df.shape == (50, 58 + 1)  # + "Relative time (s)"
    # names with apostrophe, double quote and micro sign survive intact
    assert "Coil Signal' (mV)" in df.columns
    assert 'Coil Signal" (mV)' in df.columns
    assert "Bridge 1 Excitation (µA)" in df.columns
    # text comment in the first data row does not break numeric columns
    assert df["Comment"].iloc[0].startswith("sample offset = 35.00 mm")
    assert pd.api.types.is_float_dtype(df["Moment (emu)"])
    assert df["Moment (emu)"].iloc[0] == pytest.approx(0.00385018)
    assert d.unit("Moment (emu)") == "emu"
    assert d.axis_label("Moment (emu)") == "Moment (emu)"  # unit not repeated
    # completely empty columns are hidden by default, available on request
    assert "Map 20 ()" in d.meta.empty_columns
    assert "Map 20 ()" not in d.columns()
    assert "Map 20 ()" in d.columns(show_empty=True)
    assert len(d.columns()) == 59 - len(d.meta.empty_columns)


def test_ppms_with_header_block(fx):
    d = load_file(fx("ppms_loop_header.dat"))
    assert d.meta.options.skip_rows == 30  # [Header] ... [Data]
    assert d.meta.header_lines[0] == "[Header]"
    assert d.meta.header_lines[-1] == "[Data]"
    assert any("SAMPLE_MASS" in ln for ln in d.meta.header_lines)
    assert d.data.shape[0] == 50
    assert d.data.columns[0] == "Comment"
    assert pd.api.types.is_float_dtype(d.data["Magnetic Field (Oe)"])


def test_ppms_leading_blank_line(fx):
    d = load_file(fx("ppms_loop_blank_line.dat"))
    assert d.meta.options.skip_rows == 1
    assert d.meta.options.encoding == "utf-8"
    assert d.data.shape[0] == 50
    assert d.data["Temperature (K)"].notna().sum() > 40


def test_step_scan_read_as_ten_columns(fx):
    d = load_file(fx("xrd_stepscan.dat"))
    o = d.meta.options
    assert (o.delimiter, o.skip_rows, o.header_row) == (WHITESPACE, 5, None)
    assert d.data.shape == (50, 10)
    assert d.data.iloc[0, :3].tolist() == [150, 154, 147]
    assert "MeasureDateTime" in d.meta.header_lines[4]


@pytest.mark.parametrize("name", ["sps_log_2.CSV", "sps_log.csv"])
def test_sps_log_semicolon_decimal_comma_units_row(fx, name):
    d = load_file(fx(name))
    o = d.meta.options
    assert (o.encoding, o.delimiter, o.decimal, o.header_row, o.units_row) == (
        "iso-8859-1",
        ";",
        ",",
        1,
        2,
    )
    df = d.data
    assert df.shape[0] == 50
    # trailing spaces stripped from names and units
    assert "SV Temperature" in df.columns and "SV Force" in df.columns
    assert d.unit("SV Temperature") == "°C"
    assert d.unit("AV abs. pressure") == "mbar(a"
    assert d.axis_label("AV Force") == "AV Force (kN)"
    # decimal comma and exponent notation: 1,00E3 -> 1000
    assert df["Vacuum"].iloc[0] == 1000.0
    assert pd.api.types.is_float_dtype(df["AV Control TC"])
    # combined date/time + elapsed seconds
    assert o.combine_date_time == ("Datum", "Zeit")
    assert pd.api.types.is_datetime64_any_dtype(df["Datetime"])
    assert df["Elapsed (s)"].iloc[0] == 0
    assert df["Elapsed (s)"].iloc[49] == 49
    assert d.unit("Elapsed (s)") == "s"
    assert d.meta.derived_columns == ["Datetime", "Elapsed (s)", "Process time (s)"]


def test_sps_first_timestamp(fx):
    df = load(fx("sps_log.csv"))
    assert df["Datetime"].iloc[0] == pd.Timestamp("2020-01-01 09:00:00")


def test_monthly_counts_hash_column_and_month_dates(fx):
    d = load_file(fx("monthly_counts.csv"))
    assert list(d.data.columns) == ["Month", "#Count"]  # '#' is not a comment
    assert d.meta.options.comment_prefix is None
    assert d.meta.options.parse_dates == ("Month",)
    assert d.data["Month"].iloc[0] == pd.Timestamp("2001-01-01")
    assert d.data["#Count"].iloc[0] == 237
    # "parse as date" can be switched off
    opts = d.meta.options.with_changes(parse_dates=())
    assert load(fx("monthly_counts.csv"), opts)["Month"].iloc[0] == "2001-01"


def test_iso_timestamps_and_text_column(fx):
    d = load_file(fx("daily_scores.csv"))
    assert list(d.data.columns) == ["Date", "Score", "Phase"]
    assert pd.api.types.is_datetime64_any_dtype(d.data["Date"])
    assert d.data["Phase"].iloc[0] == "Phase A"


def test_parquet_datetime_index_becomes_column(fx):
    d = load_file(fx("daily_prices.parquet"))
    df = d.data
    assert list(df.columns) == ["datetime_utc", "price_eur_mwh"]
    assert str(df["datetime_utc"].dt.tz) == "UTC"
    assert d.meta.date_columns == ["datetime_utc"]
    assert len(df) == 50


@pytest.mark.parametrize("name", ["hourly_prices.parquet", "daily_weather.parquet"])
def test_parquet_range_index_not_added(fx, name):
    df = load(fx(name))
    assert "index" not in df.columns
    assert "datetime_utc" in df.columns or "start_utc" in df.columns


def test_parquet_has_no_import_options(fx):
    from plotlab.loaders import LoadError

    with pytest.raises(LoadError):
        detect_options(fx("hourly_prices.parquet"))
