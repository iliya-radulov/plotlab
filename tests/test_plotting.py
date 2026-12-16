"""plotting.py on a plain matplotlib Figure (no window)."""

import matplotlib

matplotlib.use("Agg")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402
from matplotlib.collections import LineCollection, PathCollection  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

from plotlab.loaders import load_file  # noqa: E402
from plotlab.plotting import (  # noqa: E402
    PLOT_TYPES,
    PlotSpec,
    minmax_indices,
    regular_grid,
    render,
)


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


# ---------------------------------------------------------------- Phase 2b: error bars


def _errorbar_lines(ax):
    from matplotlib.collections import LineCollection as LC

    return [c for c in ax.collections if isinstance(c, LC)]


@pytest.fixture
def with_errors(three_cols):
    return three_cols.assign(ea=0.1, et=0.05)


@pytest.mark.parametrize("kind", ["line", "scatter", "line+markers"])
def test_y_and_x_error_bars(with_errors, kind):
    fig = Figure()
    r = render(fig, with_errors, PlotSpec(kind, "t", ("a",), xerr="et", yerr="ea"))
    segs = _errorbar_lines(fig.axes[0])
    assert len(segs) == 2  # one collection for X bars, one for Y bars
    ybars = [s for s in segs if np.allclose(np.diff(s.get_segments()[0][:, 0]), 0)][0]
    first = ybars.get_segments()[0]
    assert first[1, 1] - first[0, 1] == pytest.approx(0.2)  # +/- 0.1
    assert r.warnings == []


def test_error_bars_on_bar_chart(with_errors):
    fig = Figure()
    render(fig, with_errors.head(4), PlotSpec("bar", "t", ("b",), yerr="ea"))
    assert len(fig.axes[0].patches) == 4
    assert _errorbar_lines(fig.axes[0])


def test_error_bars_with_color_by(with_errors):
    fig = Figure()
    render(fig, with_errors, PlotSpec("scatter", "t", ("a",), color_by="b", yerr="ea"))
    assert len(fig.axes) == 2 and _errorbar_lines(fig.axes[0])


def test_negative_errors_use_their_size(with_errors):
    df = with_errors.assign(ea=-0.1)
    r = render(Figure(), df, PlotSpec("scatter", "t", ("a",), yerr="ea"))
    assert any("negative values" in w for w in r.warnings)


def test_error_bars_survive_downsampling():
    n = 300_000
    df = pd.DataFrame({"x": np.arange(n, dtype=float), "y": np.sin(np.arange(n)), "e": 0.1})
    r = render(Figure(), df, PlotSpec("line", "x", ("y",), yerr="e"), max_points=10_000)
    assert r.downsampled


def test_ppms_moment_with_std_err(fx):
    d = load_file(fx("ppms_loop.dat"))
    fig = Figure()
    spec = PlotSpec("scatter", "Magnetic Field (Oe)", ("Moment (emu)",), yerr="M. Std. Err. (emu)")
    r = render(fig, d.data, spec, d.axis_label)
    assert _errorbar_lines(fig.axes[0]) and r.warnings == []


# ---------------------------------------------------------------- Phase 2b: heatmap, contour


def _regular():
    x, y = np.meshgrid(np.linspace(0, 1, 30), np.linspace(-1, 1, 20))
    z = np.sin(3 * x) * y
    return pd.DataFrame({"x": x.ravel(), "y": y.ravel(), "z": z.ravel()})


def _scattered(n=400):
    rng = np.random.default_rng(1)
    x, y = rng.uniform(0, 1, n), rng.uniform(-1, 1, n)
    return pd.DataFrame({"x": x, "y": y, "z": np.sin(3 * x) * y})


def test_regular_grid_detection():
    df = _regular().sample(frac=1, random_state=0)  # order does not matter
    g = regular_grid(df["x"].to_numpy(), df["y"].to_numpy(), df["z"].to_numpy())
    assert g is not None and g.z.shape == (20, 30) and not np.isnan(g.z).any()
    s = _scattered()
    assert regular_grid(s["x"].to_numpy(), s["y"].to_numpy(), s["z"].to_numpy()) is None


def test_regular_grid_with_float_noise_and_missing_cells():
    df = _regular()
    df["x"] = df["x"] + 1e-13 * np.random.default_rng(0).normal(size=len(df))
    df = df.drop(index=[3, 50, 51])
    g = regular_grid(df["x"].to_numpy(), df["y"].to_numpy(), df["z"].to_numpy())
    assert g.z.shape == (20, 30) and np.isnan(g.z).sum() == 3


def test_heatmap_regular_grid():
    from matplotlib.collections import QuadMesh

    fig = Figure()
    r = render(fig, _regular(), PlotSpec("heatmap", "x", ("y",), z="z"))
    ax = fig.axes[0]
    assert any(isinstance(c, QuadMesh) for c in ax.collections)
    assert fig.axes[1].get_ylabel() == "z"  # colorbar
    assert any("Regular grid 30 × 20" in n for n in r.notes)
    assert (ax.get_xlabel(), ax.get_ylabel()) == ("x", "y")
    fig.canvas.draw()


def test_heatmap_scattered_points():
    from matplotlib.collections import TriMesh

    fig = Figure()
    r = render(fig, _scattered(), PlotSpec("heatmap", "x", ("y",), z="z"))
    assert any(isinstance(c, TriMesh) for c in fig.axes[0].collections)
    assert any("Scattered points (400), triangulated" in n for n in r.notes)
    fig.canvas.draw()


@pytest.mark.parametrize("make", [_regular, _scattered])
def test_contour(make):
    fig = Figure()
    r = render(fig, make(), PlotSpec("contour", "x", ("y",), z="z", levels=7))
    ax = fig.axes[0]
    filled = [c for c in ax.collections if getattr(c, "filled", False)]
    assert filled and len(filled[0].levels) <= 9
    assert r.warnings == []
    fig.canvas.draw()


def test_heatmap_needs_z(three_cols):
    r = render(Figure(), three_cols, PlotSpec("heatmap", "t", ("a",)))
    assert "Heatmap needs a Z column." in r.warnings


def test_heatmap_points_on_a_line_give_message_not_crash():
    df = pd.DataFrame({"x": np.arange(10.0), "y": np.arange(10.0), "z": np.arange(10.0)})
    r = render(Figure(), df, PlotSpec("heatmap", "x", ("y",), z="z"))
    assert any("Could not triangulate" in w for w in r.warnings)


def test_heatmap_uses_first_y_only():
    df = _regular().assign(y2=1.0)
    r = render(Figure(), df, PlotSpec("heatmap", "x", ("y", "y2"), z="z"))
    assert any("first Y column only" in w for w in r.warnings)


# ---------------------------------------------------------------- heatmap on non-map data


@pytest.mark.parametrize("kind", ["heatmap", "contour"])
def test_time_series_is_not_interpolated(fx, kind):
    """SPS log: temperature and pressure against time trace a path, not an area."""
    d = load_file(fx("sps_log.csv"))
    fig = Figure()
    spec = PlotSpec(kind, "Process time (s)", ("SV Temperature",), z="AV abs. pressure")
    r = render(fig, d.data, spec, d.axis_label)
    ax = fig.axes[0]
    assert any("lie along a path" in w for w in r.warnings)
    assert len(ax.collections) == 1 and isinstance(ax.collections[0], PathCollection)
    assert fig.axes[1].get_ylabel() == "AV abs. pressure (mbar(a)"  # unit as in the file


def test_curve_detection():
    from plotlab.plotting import follows_a_curve

    t = np.arange(1000.0)
    assert follows_a_curve(t, np.sin(t / 100))  # time series
    assert follows_a_curve(t, np.round(np.sin(t / 100), 1))  # quantized readings
    s = _scattered(1000)
    assert not follows_a_curve(s["x"].to_numpy(), s["y"].to_numpy())


def test_scattered_area_with_a_hole_leaves_the_hole_empty():
    from matplotlib.collections import TriMesh

    s = _scattered(3000)
    s = s[(s["x"] - 0.5) ** 2 + s["y"] ** 2 > 0.3**2]  # a round hole in the middle
    fig = Figure()
    r = render(fig, s, PlotSpec("heatmap", "x", ("y",), z="z"))
    mesh = [c for c in fig.axes[0].collections if isinstance(c, TriMesh)]
    assert mesh and r.warnings == []
    assert any("across gaps left empty" in n for n in r.notes)


# ---------------------------------------------------------------- grid and date ticks (3.0 fixes)


@pytest.mark.parametrize("kind", ["heatmap", "contour"])
def test_grid_is_behind_heatmap_and_contour(kind):
    fig = Figure()
    render(fig, _regular(), PlotSpec(kind, "x", ("y",), z="z", grid=True))
    ax = fig.axes[0]
    assert ax.get_axisbelow() is True
    fig.canvas.draw()  # axis zorder is set from axisbelow at draw time
    assert all(c.get_zorder() > ax.xaxis.get_zorder() for c in ax.collections)


@pytest.mark.parametrize(
    "seconds, expected",
    [
        (0.5, "09:00:41.0"),
        (5, "09:00:42"),
        (30, "09:00:45"),
        (120, "09:01:15"),
        (300, "09:02"),
    ],
)
def test_short_date_ranges_show_full_times(seconds, expected):
    t = pd.Timestamp("2020-01-01 09:00:41") + pd.to_timedelta(np.linspace(0, seconds, 50), "s")
    df = pd.DataFrame({"t": t, "v": np.arange(50.0)})
    fig = Figure(figsize=(8, 4))
    render(fig, df, PlotSpec("line", "t", ("v",)))
    fig.canvas.draw()
    ax = fig.axes[0]
    labels = [lbl.get_text() for lbl in ax.get_xticklabels()]
    assert expected in labels
    assert all(":" in lbl for lbl in labels)  # never a bare "41" or "40.9"
    assert ax.xaxis.get_major_formatter().get_offset() == "2020-Jan-01"
