"""Warnings, option validation and derived columns (fixes after Phase 1)."""

import pandas as pd
import pytest

from plotlab.loaders import WHITESPACE, ImportOptions, LoadError, detect_options, load_file


def _warns(d, text):
    return any(text in w for w in d.meta.warnings)


# ---------------------------------------------------------------- wrong decimal separator


def test_wrong_decimal_warns_and_suggests_comma(fx):
    opts, _ = detect_options(fx("sps_log.csv"))
    d = load_file(fx("sps_log.csv"), opts.with_changes(decimal="."))
    assert _warns(d, "look like numbers but were read as text")
    assert _warns(d, "try ','")
    assert _warns(d, "'AV Pyro top'")


def test_wrong_decimal_warns_and_suggests_dot(tmp_path):
    p = tmp_path / "dots.txt"
    p.write_text("a;b\n" + "".join(f"{i}.5;{i}.25\n" for i in range(6)))
    d = load_file(p, ImportOptions(delimiter=";", decimal=","))
    assert _warns(d, "try '.'")


def test_correct_decimal_gives_no_warning(fx):
    d = load_file(fx("sps_log.csv"))
    assert d.meta.warnings == []


# ---------------------------------------------------------------- single column


def test_single_column_warns(fx):
    # semicolon delimiter on a comma file -> one column
    d = load_file(fx("monthly_counts.csv"), ImportOptions(delimiter=";", header_row=1))
    assert d.data.shape[1] == 1
    assert _warns(d, "single column (delimiter: semicolon)")


def test_single_column_file_warns_even_if_correct(tmp_path):
    p = tmp_path / "one.txt"
    p.write_text("".join(f"{i}.0\n" for i in range(10)))
    d = load_file(p)
    assert d.data.shape[1] == 1
    assert _warns(d, "single column")


def test_two_columns_do_not_warn(fx):
    assert not _warns(load_file(fx("xrd_pattern.xy")), "single column")


# ---------------------------------------------------------------- option validation


@pytest.mark.parametrize(
    "change, message",
    [
        (dict(skip_rows=-1), "Skip first lines must be 0 or more"),
        (dict(skip_footer=-2), "Skip last lines must be 0 or more"),
        (dict(header_row=0), "Header row must be 1 or more"),
        (dict(units_row=-1), "Units row must be 1 or more"),
        (dict(header_row=2, units_row=2), "both 2"),
        (dict(decimal=";"), "Decimal separator must be"),
    ],
)
def test_invalid_options_give_clear_error(fx, change, message):
    opts = ImportOptions(delimiter=WHITESPACE, header_row=None).with_changes(**change)
    assert any(message in p for p in opts.problems())
    with pytest.raises(LoadError, match="Invalid import settings"):
        load_file(fx("xrd_pattern.xy"), opts)


def test_detected_options_have_no_problems(fx):
    for name in ("xrd_pattern.xy", "sps_log.csv", "ppms_loop.dat"):
        assert detect_options(fx(name))[0].problems() == []


def test_units_row_with_numbers_warns(fx):
    # SPS log with the units row set to the first data row
    opts, _ = detect_options(fx("sps_log.csv"))
    d = load_file(fx("sps_log.csv"), opts.with_changes(units_row=3))
    assert _warns(d, "Units row 3 contains numbers")


# ---------------------------------------------------------------- derived columns


def test_sps_process_time_in_seconds(fx):
    d = load_file(fx("sps_log.csv"))
    df = d.data
    cols = list(df.columns)
    assert "P.Zeit" in cols  # original kept
    assert cols.index("Process time (s)") == cols.index("P.Zeit") + 1
    assert pd.api.types.is_float_dtype(df["Process time (s)"])
    assert df["Process time (s)"].iloc[0] == 0.0
    # each row is one second later in the fixture
    first = df["P.Zeit"].iloc[-1]
    h, m, s = (int(x) for x in first.split(":"))
    assert df["Process time (s)"].iloc[-1] == h * 3600 + m * 60 + s
    assert d.unit("Process time (s)") == "s"
    assert d.axis_label("Process time (s)") == "Process time (s)"
    assert "Process time (s)" in d.meta.derived_columns


def test_ppms_relative_time(fx):
    d = load_file(fx("ppms_loop.dat"))
    df = d.data
    cols = list(df.columns)
    assert "Time Stamp (sec)" in cols  # original kept
    assert cols.index("Relative time (s)") == cols.index("Time Stamp (sec)") + 1
    assert df["Relative time (s)"].iloc[0] == 0.0
    expected = df["Time Stamp (sec)"] - df["Time Stamp (sec)"].iloc[0]
    assert (df["Relative time (s)"] == expected).all()
    assert d.meta.units["Relative time (s)"] == "s"
    assert "Relative time (s)" in d.meta.derived_columns


def test_ppms_relative_time_starts_at_first_valid_value(tmp_path):
    p = tmp_path / "ppms.csv"
    rows = ["Time Stamp (sec),Moment (emu)", ",1.0"] + [f"{100 + i},{i}.5" for i in range(6)]
    p.write_text("\n".join(rows) + "\n")
    df = load_file(p).data
    assert pd.isna(df["Relative time (s)"].iloc[0])
    assert df["Relative time (s)"].iloc[1:].tolist() == [0, 1, 2, 3, 4, 5]


def test_bad_process_time_is_left_alone_with_warning(tmp_path):
    p = tmp_path / "sps.csv"
    rows = ["P.Zeit,T"] + [f"step {i},{i}.5" for i in range(6)]
    p.write_text("\n".join(rows) + "\n")
    d = load_file(p)
    assert "Process time (s)" not in d.data.columns
    assert _warns(d, "not in hh:mm:ss form")
