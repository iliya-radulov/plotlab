"""Several files in one plot: the controller (no window)."""

import matplotlib

matplotlib.use("Agg")

import time  # noqa: E402

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402
from matplotlib.colors import to_hex  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

from plotlab.gui.controller import (  # noqa: E402
    COLOR_CYCLE,
    MAX_DATASETS,
    PlotController,
)
from plotlab.loaders import LoadError, PresetStore  # noqa: E402

PPMS = "ppms_loop.dat"


@pytest.fixture
def ctl(tmp_path):
    return PlotController(PresetStore(tmp_path / "presets.json"))


def scans(tmp_path, n=3, rows=50, unit="deg"):
    """n XRD-like files: 2theta, intensity."""
    out = []
    x = np.linspace(10, 80, rows)
    for i in range(n):
        p = tmp_path / f"scan{i + 1}.csv"
        y = 100 + 50 * np.exp(-((x - 30 - 5 * i) ** 2) / 4)
        pd.DataFrame({f"2theta ({unit})": x, "I (counts)": y}).to_csv(p, index=False)
        out.append(p)
    return out


def legend_texts(fig):
    for ax in fig.axes:
        if ax.get_legend() is not None:
            return [t.get_text() for t in ax.get_legend().get_texts()]
    return []


def test_one_file_behaves_as_before(ctl, tmp_path):
    (p,) = scans(tmp_path, 1)
    ctl.open(p)
    assert len(ctl.datasets) == 1 and ctl.active_index == 0
    fig = Figure()
    ctl.render(fig)
    ax = fig.axes[0]
    assert ax.get_xlabel() == "2theta (deg)" and ax.get_ylabel() == "I (counts)"
    assert to_hex(ax.get_lines()[0].get_color()) == "#1f77b4"  # matplotlib's first, as before
    assert ctl.describe() == "scan1.csv: 50 rows, 2 columns"


def test_add_remove_reorder_and_active(ctl, tmp_path):
    a, b, c = scans(tmp_path)
    ctl.open(a)
    ctl.add_file(b)
    ctl.add_file(c)
    names = [d.label_text for d in ctl.datasets]
    assert names == ["scan1.csv", "scan2.csv", "scan3.csv"]
    assert ctl.active_index == 2 and ctl.path == c  # the added file is active
    assert [d.color for d in ctl.datasets] == [None, COLOR_CYCLE[1], COLOR_CYCLE[2]]
    assert ctl.describe().endswith("3 files in the plot")

    assert ctl.move_dataset(2, -1) == 1
    assert [d.label_text for d in ctl.datasets] == ["scan1.csv", "scan3.csv", "scan2.csv"]
    assert ctl.active_index == 1 and ctl.path == c  # the active one moved along
    ctl.set_active(0)
    assert ctl.path == a
    ctl.remove_dataset(1)
    assert [d.label_text for d in ctl.datasets] == ["scan1.csv", "scan2.csv"]
    assert ctl.active_index == 0
    ctl.remove_dataset(0)
    assert ctl.path == b and ctl.active_index == 0
    ctl.remove_dataset(0)
    assert ctl.loaded is None and len(ctl.datasets) == 1  # an empty plot again
    with pytest.raises(IndexError):
        ctl.set_active(3)


def test_open_starts_a_new_plot(ctl, tmp_path):
    a, b, c = scans(tmp_path)
    ctl.open(a)
    ctl.add_file(b)
    ctl.open(c)
    assert [d.label_text for d in ctl.datasets] == ["scan3.csv"]


def test_first_add_is_an_open(ctl, tmp_path):
    (a,) = scans(tmp_path, 1)
    ctl.add_file(a)
    assert [d.label_text for d in ctl.datasets] == ["scan1.csv"]


def test_shared_axes_legend_and_colours(ctl, tmp_path):
    a, b, c = scans(tmp_path)
    ctl.open(a)
    ctl.add_file(b)
    ctl.add_file(c)
    ctl.set_display(1, name="annealed")
    ctl.update_spec(legend_loc="upper left", title="three scans", xlim=(20.0, 60.0))
    fig = Figure()
    result = ctl.render(fig)
    ax = fig.axes[0]
    assert legend_texts(fig) == ["scan1.csv", "annealed", "scan3.csv"]
    assert ax.get_legend()._loc == 2  # upper left
    assert [ln.get_color() for ln in ax.get_lines()] == list(COLOR_CYCLE[:3])
    assert ax.get_xlabel() == "2theta (deg)" and ax.get_ylabel() == "I (counts)"
    assert ax.get_title() == "three scans" and ax.get_xlim() == (20.0, 60.0)
    assert result.n_points == 150 and not result.warnings and not result.notes


def test_different_units_use_the_first_label_with_a_note(ctl, tmp_path):
    (a,) = scans(tmp_path, 1, unit="deg")
    sub = tmp_path / "rad"
    sub.mkdir()
    (b,) = scans(sub, 1, unit="rad")
    ctl.open(a)
    ctl.add_file(b)
    fig = Figure()
    result = ctl.render(fig)
    assert fig.axes[0].get_xlabel() == "2theta (deg)"
    assert any("X label: the datasets use different columns or units" in n for n in result.notes)
    ctl.update_spec(xlabel="angle")
    ctl.render(fig)
    assert fig.axes[0].get_xlabel() == "angle"


def test_several_y_columns_and_hidden_datasets(ctl, tmp_path, fx):
    a, b = scans(tmp_path, 2)
    ctl.open(a)
    ctl.add_file(fx(PPMS))
    ctl.update_spec(x="Temperature (K)", ys=["Moment (emu)", "Magnetic Field (Oe)"])
    fig = Figure()
    ctl.render(fig)
    texts = legend_texts(fig)
    assert texts[1:] == [
        f"{PPMS}: Moment (emu)",
        f"{PPMS}: Magnetic Field (Oe)",
    ]
    lines = fig.axes[0].get_lines()
    assert lines[1].get_color() == lines[2].get_color()  # one colour per dataset
    assert lines[1].get_linestyle() != lines[2].get_linestyle()
    ctl.set_display(1, visible=False)
    ctl.render(fig)
    assert legend_texts(fig) == ["I (counts)"]  # one dataset left: labelled as before
    assert len(fig.axes[0].get_lines()) == 1
    ctl.set_display(0, visible=False)
    result = ctl.render(fig)
    assert result.warnings == ["Every dataset is hidden (Datasets list)."]


def test_right_axis(ctl, tmp_path, fx):
    (a,) = scans(tmp_path, 1)
    ctl.open(a)
    ctl.add_file(fx(PPMS))
    ctl.set_display(1, y_axis="right")
    fig = Figure()
    ctl.render(fig)
    left, right = fig.axes
    assert left.get_ylabel() == "I (counts)"
    assert right.get_ylabel() == ctl.label(ctl.spec.ys[0])
    assert len(left.get_lines()) == 1 and len(right.get_lines()) == 1
    assert legend_texts(fig) == ["scan1.csv", PPMS]


def test_mixed_x_types_are_refused(ctl, tmp_path, fx):
    (a,) = scans(tmp_path, 1)
    ctl.open(a)
    with pytest.raises(LoadError, match="Numbers and dates cannot share one X axis"):
        ctl.add_file(fx("daily_prices.parquet"))
    assert len(ctl.datasets) == 1
    # a file whose default X is a date, but which has numbers: X becomes a number column
    result = ctl.add_file(fx("sps_log.csv"))
    assert ctl.x_kind() == "number"
    assert result.notes == [
        "X of sps_log.csv switched to 'AV Pyro top (°C)' to match the numbers on the plot's"
        " X axis."
    ]
    # the user makes X a date later: that dataset is left out of the drawing
    ctl.update_spec(x="Datetime")
    ctl.set_active(0)
    fig = Figure()
    result = ctl.render(fig)
    assert any("sps_log.csv is not drawn" in w for w in result.warnings)
    assert len(fig.axes[0].get_lines()) == 1


def test_dates_plot_refuses_numbers(ctl, tmp_path, fx):
    ctl.open(fx("daily_prices.parquet"))
    with pytest.raises(LoadError, match="the plot has dates on X and it has no date column"):
        ctl.add_file(tmp_path.joinpath(scans(tmp_path, 1)[0].name))


def test_per_dataset_formula_and_fit(ctl, tmp_path):
    a, b = scans(tmp_path, 2)
    ctl.open(a)
    ctl.formula.set_formula(r"y = h \exp(-\frac{(x - m)^2}{4}) + c")
    for n, v in dict(h=50, m=30, c=100).items():
        ctl.formula.set_param(n, v, lo=-1000, hi=1000)
    assert ctl.fit.run().ok
    m_first = ctl.fit.current_result().values["m"]
    ctl.add_file(b)
    assert ctl.formula.text == "" and ctl.fit.current_result() is None  # its own state
    ctl.formula.set_formula(r"y = h \exp(-\frac{(x - m)^2}{4}) + c")
    for n, v in dict(h=50, m=36, c=100).items():
        ctl.formula.set_param(n, v, lo=-1000, hi=1000)
    assert ctl.fit.run().ok
    assert ctl.fit.current_result().values["m"] == pytest.approx(35, abs=1e-3)
    fig = Figure()
    ctl.render(fig)
    fit_lines = [ln for ln in fig.axes[0].get_lines() if ln.get_linestyle() == "--"]
    assert len(fit_lines) == 1  # only the active dataset's fit is drawn
    # in the dataset's own colour, dashed and thicker
    assert to_hex(fit_lines[0].get_color()) == ctl.color_of(ctl.active).lower()
    assert fit_lines[0].get_linewidth() > fig.axes[0].get_lines()[0].get_linewidth()
    ctl.set_active(0)
    assert ctl.fit.current_result().values["m"] == pytest.approx(m_first)
    assert m_first == pytest.approx(30, abs=1e-3)


def test_display_settings_are_checked(ctl, tmp_path):
    a, b = scans(tmp_path, 2)
    ctl.open(a)
    ctl.add_file(b)
    for bad in (
        {"color": "red"},
        {"linestyle": "wavy"},
        {"marker": "*"},
        {"y_axis": "top"},
        {"name": "x" * 201},
        {"size": 3},
    ):
        with pytest.raises(ValueError):
            ctl.set_display(1, **bad)
    ctl.set_display(1, color="#ff0000", marker="s", linestyle=":")
    fig = Figure()
    ctl.render(fig)
    line = fig.axes[0].get_lines()[1]
    assert line.get_color() == "#ff0000" and line.get_marker() == "s"
    assert line.get_linestyle() == ":"


def test_at_most_20_files(ctl, tmp_path):
    (a,) = scans(tmp_path, 1)
    ctl.open(a)
    for _ in range(MAX_DATASETS - 1):
        ctl.add_file(a)
    with pytest.raises(LoadError, match="at most 20 files"):
        ctl.add_file(a)


def test_heatmap_shows_the_active_dataset(ctl, tmp_path):
    a, b = scans(tmp_path, 2)
    ctl.open(a)
    ctl.add_file(b)
    ctl.update_spec(plot_type="heatmap", z="I (counts)")
    result = ctl.render(Figure())
    assert any("shows one dataset: the active one (scan2.csv)" in w for w in result.warnings)


def test_ten_datasets_of_5000_points_draw_fast(ctl, tmp_path):
    files = scans(tmp_path, 10, rows=5000)
    ctl.open(files[0])
    for f in files[1:]:
        ctl.add_file(f)
    fig = Figure(figsize=(10, 6))
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    canvas = FigureCanvasAgg(fig)
    ctl.render(fig)
    canvas.draw()  # warm-up (fonts)
    start = time.perf_counter()
    result = ctl.render(fig)
    canvas.draw()
    took = time.perf_counter() - start
    assert result.n_points == 50_000 and len(fig.axes[0].get_lines()) == 10
    assert took < 1.5, f"redraw took {took:.2f} s"


def test_fit_formula_and_residuals_in_the_dataset_colour(ctl, tmp_path):
    a, b = scans(tmp_path, 2)
    ctl.open(a)
    ctl.formula.set_formula(r"y = h \exp(-\frac{(x - m)^2}{4}) + c")
    for n, v in dict(h=50, m=30, c=100).items():
        ctl.formula.set_param(n, v, lo=-1000, hi=1000)
    ctl.formula.show_curve = True
    ctl.fit.show_residuals = True
    assert ctl.fit.run().ok
    fig = Figure()
    ctl.render(fig)  # one dataset without its own colour: matplotlib's first colour
    main, res = fig.axes
    styles = {ln.get_linestyle(): to_hex(ln.get_color()) for ln in main.get_lines()}
    assert styles == {"-": "#1f77b4", ":": "#1f77b4", "--": "#1f77b4"}
    assert to_hex(res.get_lines()[0].get_color()) == "#1f77b4"
    ctl.set_display(0, color="#00aa00")
    ctl.render(fig)
    main, res = fig.axes
    assert {to_hex(ln.get_color()) for ln in main.get_lines()} == {"#00aa00"}
    assert to_hex(res.get_lines()[0].get_color()) == "#00aa00"
    ctl.add_file(b)  # several datasets: the active one's colour from the cycle
    ctl.set_active(0)
    ctl.render(fig)
    dashed = [ln for ln in fig.axes[0].get_lines() if ln.get_linestyle() == "--"]
    assert [to_hex(ln.get_color()) for ln in dashed] == ["#00aa00"]
    assert not any(
        to_hex(ln.get_color()) == "#d62728" for ax in fig.axes for ln in ax.get_lines()
    )  # no hard-coded red
