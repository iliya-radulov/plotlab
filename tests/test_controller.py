"""The GUI logic (PlotController) without any window."""

import matplotlib

matplotlib.use("Agg")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

from plotlab.gui.controller import PlotController  # noqa: E402
from plotlab.loaders import WHITESPACE, ImportOptions, LoadError, PresetStore  # noqa: E402


@pytest.fixture
def ctl(tmp_path):
    return PlotController(PresetStore(tmp_path / "presets.json"))


@pytest.fixture
def csv3(tmp_path):
    p = tmp_path / "three.csv"
    x = np.arange(10.0)
    pd.DataFrame({"x": x, "y1": x**2, "y2": -x}).to_csv(p, index=False)
    return p


def test_acceptance_1_csv_three_columns(ctl, csv3):
    """Open a 3-column CSV, plot col 1 vs 2 and 1 vs 3, switch line <-> scatter."""
    ctl.open(csv3)
    assert ctl.spec.x == "x" and ctl.spec.ys == ("y1",)  # default mapping
    ctl.update_spec(ys=["y1", "y2"])
    fig = Figure()
    ctl.render(fig)
    assert len(fig.axes[0].lines) == 2
    ctl.update_spec(plot_type="scatter")
    ctl.render(fig)
    assert len(fig.axes[0].lines) == 0 and len(fig.axes[0].collections) == 2
    ctl.update_spec(plot_type="line")
    ctl.render(fig)
    assert len(fig.axes[0].lines) == 2


def test_acceptance_2_parquet(ctl, fx):
    ctl.open(fx("daily_prices.parquet"))
    assert not ctl.is_text and ctl.options is None
    assert ctl.columns() == ["datetime_utc", "price_eur_mwh"]
    assert ctl.spec.x == "datetime_utc" and ctl.spec.ys == ("price_eur_mwh",)
    fig = Figure()
    for kind in ("line", "scatter"):
        ctl.update_spec(plot_type=kind)
        ctl.render(fig)


def test_acceptance_3_text_columns_as_in_editor(ctl, fx):
    ctl.open(fx("xrd_pattern.xy"))
    assert ctl.columns() == ["col1", "col2"]
    assert ctl.preview_table().shape == (50, 2)


def test_default_mapping_skips_text_columns(ctl, fx):
    ctl.open(fx("ppms_loop.dat"))
    assert "Comment" in ctl.columns()
    assert "Comment" not in ctl.plottable_columns()
    assert ctl.spec.x == "Time Stamp (sec)" and ctl.spec.ys == ("Relative time (s)",)


def test_labels_with_units(ctl, fx):
    ctl.open(fx("sps_log.csv"))
    assert ctl.label("AV Force") == "AV Force (kN)"
    assert ctl.label("Moment") == "Moment"


def test_empty_columns_hidden_and_toggle(ctl, fx):
    ctl.open(fx("ppms_loop.dat"))
    n = len(ctl.columns())
    assert "Map 20 ()" not in ctl.columns()
    assert "empty hidden" in ctl.describe()
    ctl.update_spec(ys=["Moment (emu)"])
    ctl.set_show_empty(True)
    assert "Map 20 ()" in ctl.columns() and len(ctl.columns()) > n
    ctl.update_spec(color_by="Map 20 ()")
    ctl.set_show_empty(False)
    assert ctl.spec.color_by is None  # hidden column dropped from the mapping
    assert ctl.spec.ys == ("Moment (emu)",)


def test_preview_does_not_change_state(ctl, fx):
    ctl.open(fx("sps_log.csv"))
    before = ctl.loaded
    d = ctl.preview(ctl.options.with_changes(decimal="."))
    assert any("look like numbers" in w for w in d.meta.warnings)
    assert ctl.loaded is before


def test_apply_options_keeps_valid_mapping(ctl, fx):
    ctl.open(fx("xrd_pattern.xy"))
    ctl.update_spec(plot_type="scatter", title="XRD")
    r = ctl.apply_options(ctl.options.with_changes(column_names=("2theta", "I")))
    assert ctl.columns() == ["2theta", "I"]
    assert ctl.spec.x == "2theta" and ctl.spec.ys == ("I",)  # old names gone: default mapping
    assert ctl.spec.plot_type == "scatter" and ctl.spec.title == "XRD"
    assert r.warnings == []


def test_new_file_resets_labels_but_keeps_plot_type(ctl, fx, csv3):
    ctl.open(fx("xrd_pattern.xy"))
    ctl.update_spec(plot_type="scatter", title="XRD", ylog=True, xlim=(5, 6), grid=False)
    ctl.open(csv3)
    s = ctl.spec
    assert (s.plot_type, s.grid) == ("scatter", False)
    assert (s.title, s.ylog, s.xlim) == ("", False, (None, None))


def test_bad_options_raise_and_keep_file(ctl, fx):
    ctl.open(fx("xrd_pattern.xy"))
    with pytest.raises(LoadError, match="Invalid import settings"):
        ctl.apply_options(ctl.options.with_changes(skip_rows=-1))
    assert ctl.columns() == ["col1", "col2"]


def test_failed_open_keeps_previous_file(ctl, fx):
    ctl.open(fx("xrd_pattern.xy"))
    with pytest.raises(LoadError):
        ctl.open(fx("broken_binary.dat"))
    assert ctl.path.name == "xrd_pattern.xy"


def test_preset_applied_on_open(ctl, fx):
    ctl.open(fx("xrd_pattern.xy"))
    assert ctl.default_pattern() == "*.xy"
    named = ctl.options.with_changes(column_names=("2theta (deg)", "Intensity (counts)"))
    ctl.save_preset("XRD", ctl.default_pattern(), named)
    r = ctl.open(fx("xrd_pattern.xy"))
    assert r.preset == "XRD"
    assert ctl.columns() == ["2theta (deg)", "Intensity (counts)"]
    assert ctl.detected.column_names is None  # detection result is still available
    assert "preset 'XRD'" in ctl.describe()
    # changing the options by hand means the preset no longer describes them
    ctl.apply_options(ctl.detected)
    assert ctl.preset_name is None
    ctl.delete_preset("XRD")
    assert ctl.preset_list() == []


def test_save_preset_needs_name_and_pattern(ctl, fx):
    ctl.open(fx("xrd_pattern.xy"))
    with pytest.raises(ValueError):
        ctl.save_preset(" ", "*.xy", ctl.options)


def test_single_column_default_plots_against_row(ctl, tmp_path):
    p = tmp_path / "one.txt"
    p.write_text("".join(f"{i}.5\n" for i in range(10)))
    r = ctl.open(p)
    assert any("single column" in w for w in r.warnings)
    assert ctl.spec.x is None and ctl.spec.ys == ("col1",)
    fig = Figure()
    ctl.render(fig)
    assert fig.axes[0].get_xlabel() == "Row"


def test_unknown_plot_type_rejected(ctl, csv3):
    ctl.open(csv3)
    with pytest.raises(ValueError):
        ctl.update_spec(plot_type="pie")


def test_options_for_whitespace(ctl, fx):
    ctl.open(fx("xrd_pattern.xy"))
    assert ctl.options.delimiter == WHITESPACE
    assert isinstance(ctl.options, ImportOptions)
