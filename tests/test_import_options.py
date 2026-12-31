"""Manual import controls: every option can override what was detected."""

import pandas as pd
import pytest

from plotlab.loaders import WHITESPACE, ImportOptions, LoadError, detect_options, load_file


def test_detection_report_is_visible(fx):
    opts, report = detect_options(fx("sps_log.csv"))
    assert report.encoding == "iso-8859-1"
    assert report.delimiter == ";"
    assert report.decimal == ","
    assert (report.header_row, report.units_row) == (1, 2)
    assert "delimiter=semicolon" in opts.describe()


def test_no_header_gives_generic_names(fx):
    opts, _ = detect_options(fx("monthly_counts.csv"))
    d = load_file(fx("monthly_counts.csv"), opts.with_changes(header_row=None, parse_dates=()))
    assert list(d.data.columns) == ["col1", "col2"]
    assert d.data.iloc[0].tolist() == ["Month", "#Count"]


def test_column_names_override(fx):
    opts, _ = detect_options(fx("xrd_pattern.xy"))
    d = load_file(
        fx("xrd_pattern.xy"), opts.with_changes(column_names=("2theta (deg)", "I (counts)"))
    )
    assert list(d.data.columns) == ["2theta (deg)", "I (counts)"]
    assert d.axis_label("I (counts)") == "I (counts)"
    assert d.unit("2theta (deg)") == "deg"


def test_skip_rows_and_skip_footer(fx):
    opts = ImportOptions(delimiter=WHITESPACE, header_row=None, skip_rows=10, skip_footer=5)
    d = load_file(fx("xrd_pattern.xy"), opts)
    assert len(d.data) == 50 - 10 - 5
    assert d.data.iloc[0, 0] == pytest.approx(5.2)
    assert len(d.meta.header_lines) == 10 and len(d.meta.footer_lines) == 5


def test_wrong_decimal_is_visible_not_fatal(fx):
    opts, _ = detect_options(fx("sps_log.csv"))
    d = load_file(fx("sps_log.csv"), opts.with_changes(decimal="."))
    assert not pd.api.types.is_float_dtype(d.data["AV Control TC"])  # stays text


def test_wrong_encoding_gives_clear_error(fx):
    opts, _ = detect_options(fx("sps_log.csv"))
    with pytest.raises(LoadError, match="ISO-8859-1"):
        load_file(fx("sps_log.csv"), opts.with_changes(encoding="utf-8"))


def test_header_row_out_of_range(fx):
    with pytest.raises(LoadError, match="Header row 999 does not exist"):
        load_file(fx("xrd_pattern.xy"), ImportOptions(delimiter=WHITESPACE, header_row=999))


def test_comment_prefix_and_footer_detected(fx):
    d = load_file(fx("comments_footer.txt"))
    o = d.meta.options
    assert (o.skip_rows, o.header_row, o.comment_prefix, o.skip_footer) == (2, 1, "#", 1)
    assert list(d.data.columns) == ["T", "R"]
    assert d.data["T"].tolist() == [1.5, 2.5, 3.5, 4.5, 5.5]
    assert d.meta.comment_lines == ["# pause"]
    assert d.meta.footer_lines == ["END OF FILE"]
    assert d.meta.header_lines == ["# example instrument", "# operator: nobody"]


def test_whitespace_with_decimal_comma(fx):
    d = load_file(fx("whitespace_decimal_comma.txt"))
    assert (d.meta.options.delimiter, d.meta.options.decimal) == (WHITESPACE, ",")
    assert d.data.iloc[0].tolist() == [1.5, 2.25]


def test_options_roundtrip_dict():
    o = ImportOptions(
        delimiter=";", decimal=",", column_names=("a", "b"), combine_date_time=("Datum", "Zeit")
    )
    assert ImportOptions.from_dict(o.to_dict()) == o
    with pytest.raises(ValueError, match="Unknown import option"):
        ImportOptions.from_dict({"bogus": 1})


def test_presets_match_by_pattern(tmp_path):
    from plotlab.loaders import PresetStore

    store = PresetStore(tmp_path / "presets.json")
    xy = ImportOptions(delimiter=WHITESPACE, header_row=None)
    store.save("XRD xy", "*.xy", xy)
    store.save("SPS log", "sps_*.csv", ImportOptions(delimiter=";", decimal=","))
    again = PresetStore(tmp_path / "presets.json")  # persisted
    assert again.match("/some/dir/XRD_PATTERN.XY").options == xy
    assert again.match("SPS_LOG.CSV").name == "SPS log"
    assert again.match("notes.txt") is None
    again.delete("XRD xy")
    assert PresetStore(tmp_path / "presets.json").match("xrd_pattern.xy") is None


def test_blank_and_duplicate_header_names(tmp_path):
    p = tmp_path / "dups.csv"
    p.write_text("a,a,,a\n1,2,3,4\n5,6,7,8\n9,10,11,12\n13,14,15,16\n17,18,19,20\n")
    assert list(load_file(p).data.columns) == ["a", "a_2", "col3", "a_3"]
