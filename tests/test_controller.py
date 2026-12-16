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
    # a measured column against another, not time against time
    assert ctl.spec.x == "Temperature (K)" and ctl.spec.ys == ("Magnetic Field (Oe)",)


def test_labels_with_units(ctl, fx):
    ctl.open(fx("sps_log.csv"))
    assert ctl.label("AV Force") == "AV Force (kN)"
    assert ctl.label("Moment") == "Moment"


def test_empty_columns_hidden_and_toggle(ctl, fx):
    ctl.open(fx("ppms_loop.dat"))
    n = len(ctl.columns())
    assert "Map 20 ()" not in ctl.columns()
    assert "hidden)" in ctl.describe()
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


# ---------------------------------------------------------------- default mapping (fix 1)

FIXTURE_TABLES = [
    "xrd_pattern.xy",
    "two_columns_tab.dat",
    "ppms_loop.dat",
    "ppms_loop_header.dat",
    "ppms_loop_blank_line.dat",
    "xrd_stepscan.dat",
    "daily_scores.csv",
    "sps_log_2.CSV",
    "sps_log.csv",
    "monthly_counts.csv",
    "hourly_prices.parquet",
    "daily_prices.parquet",
    "daily_weather.parquet",
]


@pytest.mark.parametrize("name", FIXTURE_TABLES)
def test_default_mapping_never_gives_an_empty_plot(ctl, fx, name):
    ctl.open(fx(name))
    fig = Figure()
    r = ctl.render(fig)
    assert r.n_shown > 0, (name, ctl.spec)
    assert len(fig.axes[0].lines) == 1
    assert r.warnings == []


def test_default_mapping_sps_log_uses_datetime(ctl, fx):
    ctl.open(fx("sps_log.csv"))
    assert ctl.spec.x == "Datetime"
    (y,) = ctl.spec.ys
    assert y not in ("Nr.", "Elapsed (s)", "Process time (s)", "Datetime")
    assert y in ctl.numeric_columns()


def test_default_mapping_skips_counters_and_time(ctl, tmp_path):
    p = tmp_path / "log.csv"
    rows = ["Nr.,Time Stamp (sec),T (K),R (Ohm)"] + [
        f"{i + 1},{1000 + i}.5,{300 - i}.0,{i * 2}.5" for i in range(8)
    ]
    p.write_text("\n".join(rows) + "\n")
    ctl.open(p)
    assert ctl.spec.x == "T (K)" and ctl.spec.ys == ("R (Ohm)",)


def test_named_integer_column_is_not_a_counter():
    import pandas as pd

    from plotlab.gui.controller import is_counter

    s = pd.Series([1, 2, 3, 4])
    assert is_counter(s, "Nr.") and is_counter(s, "col1") and is_counter(s, "Index")
    assert not is_counter(s, "Temperature (K)")
    assert not is_counter(pd.Series([1.5, 2.5, 3.5]), "col1")


def test_only_counter_and_time_falls_back_to_them(ctl, tmp_path):
    p = tmp_path / "t.csv"
    p.write_text("Nr.,Time\n" + "".join(f"{i},{i * 0.5}\n" for i in range(1, 8)))
    ctl.open(p)
    assert ctl.spec.x == "Nr." and ctl.spec.ys == ("Time",)


# ---------------------------------------------------------------- remembered mapping (fix 2)


def test_remember_mapping_and_hidden_columns_per_pattern(tmp_path, fx):
    store = tmp_path / "presets.json"
    ctl = PlotController(PresetStore(store))
    ctl.open(fx("ppms_loop.dat"))
    ctl.apply_options(ctl.options, hidden=("Time Stamp (sec)", "Comment"))
    assert "Time Stamp (sec)" not in ctl.columns()
    p = ctl.remember("*.dat")
    assert p.name == "*.dat" and p.remember and ctl.preset_name == "*.dat"
    ctl.update_spec(x="Magnetic Field (Oe)", ys=["Moment (emu)"], color_by="Temperature (K)")
    saved = PresetStore(store).get("*.dat")
    assert saved.mapping["x"] == "Magnetic Field (Oe)"
    assert saved.mapping["ys"] == ["Moment (emu)"]
    assert saved.hidden_columns == ("Time Stamp (sec)", "Comment")

    again = PlotController(PresetStore(store))  # as after restarting the app
    r = again.open(fx("ppms_loop.dat"))
    assert r.preset == "*.dat"
    assert again.spec.x == "Magnetic Field (Oe)" and again.spec.ys == ("Moment (emu)",)
    assert again.spec.color_by == "Temperature (K)"
    assert "Time Stamp (sec)" not in again.columns()
    again.set_show_empty(True)
    assert "Time Stamp (sec)" in again.columns()


def test_remembered_mapping_with_missing_columns_uses_default(tmp_path, fx):
    ctl = PlotController(PresetStore(tmp_path / "p.json"))
    ctl.open(fx("xrd_pattern.xy"))
    ctl.remember("*.xy")
    ctl.presets.update("*.xy", mapping={"x": "nope", "ys": ["gone"], "color_by": None})
    ctl.open(fx("xrd_pattern.xy"))
    assert ctl.spec.x == "col1" and ctl.spec.ys == ("col2",)


def test_forget_stops_updating_mapping(tmp_path, fx):
    ctl = PlotController(PresetStore(tmp_path / "p.json"))
    ctl.open(fx("xrd_pattern.xy"))
    ctl.remember("*.xy")
    ctl.forget()
    ctl.update_spec(x="col2", ys=["col1"])
    p = ctl.presets.get("*.xy")
    assert not p.remember and p.mapping is None
    ctl.open(fx("xrd_pattern.xy"))
    assert ctl.spec.x == "col1"  # default again


def test_plain_preset_does_not_store_mapping(ctl, fx):
    ctl.open(fx("xrd_pattern.xy"))
    ctl.save_preset("XRD", "*.xy", ctl.options)
    ctl.open(fx("xrd_pattern.xy"))
    ctl.update_spec(x="col2", ys=["col1"])
    assert ctl.presets.get("XRD").mapping is None


def test_old_preset_files_still_load(tmp_path):
    import json

    p = tmp_path / "old.json"
    opts = ImportOptions(delimiter=WHITESPACE, header_row=None)
    p.write_text(
        json.dumps({"presets": [{"name": "a", "pattern": "*.xy", "options": opts.to_dict()}]})
    )
    pr = PresetStore(p).get("a")
    assert pr.options == opts and pr.hidden_columns == () and not pr.remember


# ---------------------------------------------------------------- Phase 2b


def test_heatmap_picks_a_z_column(ctl, tmp_path):
    x, y = np.meshgrid(np.arange(5.0), np.arange(4.0))
    p = tmp_path / "map.csv"
    pd.DataFrame({"X (mm)": x.ravel(), "Y (mm)": y.ravel(), "I (a.u.)": (x * y).ravel()}).to_csv(
        p, index=False
    )
    ctl.open(p)
    assert ctl.spec.x == "X (mm)" and ctl.spec.ys == ("Y (mm)",)
    ctl.update_spec(plot_type="heatmap")
    assert ctl.spec.z == "I (a.u.)"
    fig = Figure()
    r = ctl.render(fig)
    assert fig.axes[1].get_ylabel() == "I (a.u.)" and r.warnings == []
    ctl.update_spec(plot_type="contour", levels=5)
    ctl.render(fig)


def test_settings_of_other_plot_types_are_kept_but_not_used(ctl, fx):
    ctl.open(fx("ppms_loop.dat"))
    ctl.update_spec(
        x="Magnetic Field (Oe)",
        ys=["Moment (emu)"],
        color_by="Temperature (K)",
        yerr="M. Std. Err. (emu)",
    )
    ctl.update_spec(plot_type="histogram")
    e = ctl.effective_spec()
    assert e.color_by is None and e.yerr is None
    assert ctl.render(Figure()).warnings == []
    ctl.update_spec(plot_type="scatter")
    assert ctl.effective_spec().color_by == "Temperature (K)"
    assert ctl.effective_spec().yerr == "M. Std. Err. (emu)"


def test_remembered_mapping_includes_z_and_errors(tmp_path, fx):
    ctl = PlotController(PresetStore(tmp_path / "p.json"))
    ctl.open(fx("ppms_loop.dat"))
    ctl.remember("*.dat")
    ctl.update_spec(x="Magnetic Field (Oe)", ys=["Moment (emu)"], yerr="M. Std. Err. (emu)")
    again = PlotController(PresetStore(tmp_path / "p.json"))
    again.open(fx("ppms_loop.dat"))
    assert again.spec.yerr == "M. Std. Err. (emu)"
