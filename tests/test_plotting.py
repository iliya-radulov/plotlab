"""plotting.py on a plain matplotlib Figure (no window)."""

import matplotlib

matplotlib.use("Agg")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402
from matplotlib.collections import LineCollection, PathCollection  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

from plotlab.loaders import load_file  # noqa: E402
from plotlab.plotting import PLOT_TYPES, PlotSpec, minmax_indices, render  # noqa: E402


@pytest.fixture
def three_cols():
    x = np.linspace(0, 10, 50)
    return pd.DataFrame({"t": x, "a": np.sin(x), "b": np.cos(x) + 2})


def _ax(fig):
    return fig.axes[0]


def test_line_two_curves(three_cols):
    fig = Figure()
    r = render(fig, three_cols, PlotSpec("line", "t", ("a", "b")))
    ax = _ax(fig)
    assert len(ax.lines) == 2
    np.testing.assert_allclose(ax.lines[1].get_ydata(), three_cols["b"])
    assert [t.get_text() for t in ax.get_legend().get_texts()] == ["a", "b"]
    assert r.n_points == 100 and not r.downsampled and r.warnings == []


def test_scatter(three_cols):
    fig = Figure()
    render(fig, three_cols, PlotSpec("scatter", "t", ("a", "b")))
    ax = _ax(fig)
    assert len(ax.lines) == 0
    assert sum(isinstance(c, PathCollection) for c in ax.collections) == 2


def test_line_markers(three_cols):
    fig = Figure()
    render(fig, three_cols, PlotSpec("line+markers", "t", ("a",)))
    (line,) = _ax(fig).lines
    assert line.get_marker() == "o" and line.get_linestyle() == "-"


def test_histogram_uses_first_y(three_cols):
    fig = Figure()
    r = render(fig, three_cols, PlotSpec("histogram", "t", ("a", "b")))
    ax = _ax(fig)
    assert sum(p.get_height() for p in ax.patches) == 50
    assert ax.get_ylabel() == "Count" and ax.get_xlabel() == "a"
    assert any("one column" in w for w in r.warnings)


def test_bar_numeric_and_text_x(three_cols):
    fig = Figure()
    render(fig, three_cols.head(5), PlotSpec("bar", "t", ("a", "b")))
    assert len(_ax(fig).patches) == 10
    df = pd.DataFrame({"name": ["Fe", "Co", "Ni"], "m": [1.0, 2.0, 3.0]})
    render(fig, df, PlotSpec("bar", "name", ("m",)))
    ax = _ax(fig)
    assert [t.get_text() for t in ax.get_xticklabels()] == ["Fe", "Co", "Ni"]


def test_every_registered_type_draws(three_cols):
    for name in PLOT_TYPES:
        fig = Figure()
        render(fig, three_cols, PlotSpec(name, "t", ("a",)))
        fig.canvas.draw()  # Agg: really draws


def test_color_by_adds_colorbar(three_cols):
    for kind in ("line", "scatter", "line+markers"):
        fig = Figure()
        render(fig, three_cols, PlotSpec(kind, "t", ("a",), color_by="b"))
        assert len(fig.axes) == 2, kind  # plot + colorbar
        assert fig.axes[1].get_ylabel() == "b"
    fig = Figure()
    render(fig, three_cols, PlotSpec("line", "t", ("a",), color_by="b"))
    assert any(isinstance(c, LineCollection) for c in fig.axes[0].collections)


def test_axis_options(three_cols):
    fig = Figure()
    spec = PlotSpec(
        "line",
        "t",
        ("b",),
        title="T",
        xlabel="time",
        ylog=True,
        xlim=(1, 5),
        ylim=(None, 4),
        grid=False,
        legend=False,
    )
    render(fig, three_cols, spec)
    ax = _ax(fig)
    assert (ax.get_title(), ax.get_xlabel(), ax.get_ylabel()) == ("T", "time", "b")
    assert ax.get_yscale() == "log" and ax.get_xscale() == "linear"
    assert ax.get_xlim() == (1, 5) and ax.get_ylim()[1] == 4
    assert ax.get_legend() is None
    assert not any(gl.get_visible() for gl in ax.get_xgridlines())


def test_log_with_no_positive_values_stays_linear(three_cols):
    fig = Figure()
    df = three_cols.assign(neg=-1.0 - three_cols["t"])
    r = render(fig, df, PlotSpec("line", "t", ("neg",), ylog=True))
    assert _ax(fig).get_yscale() == "linear"
    assert any("no positive values" in w for w in r.warnings)


def test_units_in_axis_labels(fx):
    d = load_file(fx("sps_log.csv"))
    fig = Figure()
    render(fig, d.data, PlotSpec("line", "Process time (s)", ("AV Force",)), d.axis_label)
    ax = _ax(fig)
    assert ax.get_xlabel() == "Process time (s)"
    assert ax.get_ylabel() == "AV Force (kN)"


def test_colorbar_label_has_unit_and_no_offset(fx):
    d = load_file(fx("sps_log.csv"))
    fig = Figure()
    spec = PlotSpec("scatter", "Process time (s)", ("AV Force",), color_by="SV Temperature")
    render(fig, d.data, spec, d.axis_label)
    cbar = fig.axes[1]
    assert cbar.get_ylabel() == "SV Temperature (°C)"
    assert cbar.yaxis.get_major_formatter().get_useOffset() is False


def test_no_offset_notation_for_time_stamps(fx):
    d = load_file(fx("ppms_loop.dat"))
    fig = Figure()
    render(fig, d.data, PlotSpec("line", "Time Stamp (sec)", ("Temperature (K)",)), d.axis_label)
    fig.canvas.draw()
    ax = fig.axes[0]
    for axis in (ax.xaxis, ax.yaxis):
        fmt = axis.get_major_formatter()
        assert fmt.get_useOffset() is False
        assert fmt.get_offset() == ""  # no "+1.55e7" / "1e7" text at the axis end
    labels = [t.get_text() for t in ax.get_xticklabels() if t.get_text()]
    assert any(lbl.replace("\u2212", "-").replace(",", "").startswith("155") for lbl in labels)


def test_parquet_datetime_axis(fx):
    d = load_file(fx("daily_prices.parquet"))
    fig = Figure()
    render(fig, d.data, PlotSpec("line", "datetime_utc", ("price_eur_mwh",)), d.axis_label)
    ax = _ax(fig)
    assert ax.get_xlabel() == "datetime_utc [UTC]"
    assert type(ax.xaxis.get_major_formatter()).__name__ == "ConciseDateFormatter"
    fig.canvas.draw()


def test_text_y_is_skipped_with_warning(fx):
    d = load_file(fx("ppms_loop.dat"))
    fig = Figure()
    r = render(fig, d.data, PlotSpec("line", "Magnetic Field (Oe)", ("Comment", "Moment (emu)")))
    assert len(_ax(fig).lines) == 1
    assert any("'Comment' is not numeric" in w for w in r.warnings)


def test_no_y_selected(three_cols):
    fig = Figure()
    r = render(fig, three_cols, PlotSpec("line", "t", ()))
    assert "No Y column selected." in r.warnings


def test_unknown_column_raises(three_cols):
    with pytest.raises(ValueError, match="not in the data"):
        render(Figure(), three_cols, PlotSpec("line", "t", ("zz",)))


# ---------------------------------------------------------------- downsampling


def test_minmax_keeps_extremes_and_order():
    rng = np.random.default_rng(0)
    y = rng.normal(size=1_000_000)
    y[123_457] = 50.0
    y[987_654] = -50.0
    idx = minmax_indices(y, 10_000)
    assert len(idx) <= 10_000
    assert (np.diff(idx) > 0).all()
    assert 123_457 in idx and 987_654 in idx


def test_large_data_is_downsampled_for_display_only():
    n = 300_000
    df = pd.DataFrame({"x": np.arange(n, dtype=float), "y": np.sin(np.arange(n) / 1000)})
    df.loc[5, "y"] = 9.0
    before = df.copy()
    fig = Figure()
    r = render(fig, df, PlotSpec("line", "x", ("y",)), max_points=200_000)
    assert r.downsampled and r.n_points == n and r.n_shown <= 200_000
    assert "Showing" in r.status() and "display only" in r.status()
    assert _ax(fig).lines[0].get_ydata().max() == 9.0  # spike survives
    pd.testing.assert_frame_equal(df, before)  # data untouched


def test_small_data_not_downsampled(three_cols):
    r = render(Figure(), three_cols, PlotSpec("scatter", "t", ("a",)), max_points=200_000)
    assert not r.downsampled and r.status() == "50 points."


def test_spec_dict_roundtrip():
    s = PlotSpec("scatter", "t", ("a", "b"), color_by="c", xlim=(0, None), ylog=True)
    assert PlotSpec.from_dict(s.to_dict()) == s
