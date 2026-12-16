"""Export of the plot, the plotted data and the fit report (plotlab.export), no window."""

import matplotlib

matplotlib.use("Agg")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402
from PIL import Image  # noqa: E402

from plotlab import export as ex  # noqa: E402
from plotlab.gui.controller import PlotController  # noqa: E402
from plotlab.loaders import PresetStore  # noqa: E402


@pytest.fixture
def ctl(tmp_path):
    p = tmp_path / "peak.csv"
    x = np.linspace(-5, 5, 120)
    pd.DataFrame(
        {
            "x (mm)": x,
            "signal (V)": 3 * np.exp(-((x - 0.5) ** 2) / 2) + 1,
            "noise (V)": np.full(x.size, 0.1),
        }
    ).to_csv(p, index=False)
    c = PlotController(PresetStore(tmp_path / "presets.json"))
    c.open(p)
    c.update_spec(x="x (mm)", ys=["signal (V)"], yerr="noise (V)")
    return c


@pytest.mark.parametrize(
    "options, size",
    [
        (ex.FigureOptions(), (1890, 1181)),  # default 16 x 10 cm at 300 dpi
        (ex.FigureOptions(4, 3, "in", 100), (400, 300)),
        (ex.FigureOptions(8.5, 6, "cm", 600), (2008, 1417)),
    ],
)
def test_png_has_the_requested_pixel_size(ctl, tmp_path, options, size):
    assert options.pixels() == size
    out = ex.export_figure(ctl, tmp_path / "plot.png", options)
    with Image.open(out) as im:
        assert im.size == size


def test_transparent_png(ctl, tmp_path):
    out = ex.export_figure(ctl, tmp_path / "t.png", ex.FigureOptions(4, 3, "in", 50, True))
    with Image.open(out) as im:
        assert im.mode == "RGBA" and im.getpixel((0, 0))[3] == 0


@pytest.mark.parametrize("ext, magic", [("pdf", b"%PDF"), ("svg", b"<?xml")])
def test_vector_formats(ctl, tmp_path, ext, magic):
    out = ex.export_figure(ctl, tmp_path / f"plot.{ext}")
    data = out.read_bytes()
    assert len(data) > 1000 and data.startswith(magic)


def test_zoomed_view_is_exported_as_shown(ctl):
    fig = ex.export_figure_object(ctl, ex.FigureOptions(), view=[((0.0, 1.0), (0.0, 5.0))])
    assert fig.axes[0].get_xlim() == (0.0, 1.0) and fig.axes[0].get_ylim() == (0.0, 5.0)
    w, h = fig.get_size_inches() * 300
    assert (round(w), round(h)) == (1890, 1181)
    # a view from another layout (e.g. residual panel switched since) is ignored
    fig = ex.export_figure_object(ctl, ex.FigureOptions(), view=[((0, 1), (0, 1))] * 2)
    assert fig.axes[0].get_xlim() != (0.0, 1.0)


@pytest.mark.parametrize(
    "options, message",
    [
        (ex.FigureOptions(0, 10), "above 0"),
        (ex.FigureOptions(16, 10, "mm"), "Unknown unit"),
        (ex.FigureOptions(16, 10, "cm", 5), "DPI"),
        (ex.FigureOptions(200, 200, "in", 2400), "too large"),
    ],
)
def test_bad_figure_options(ctl, tmp_path, options, message):
    with pytest.raises(ex.ExportError, match=message):
        ex.export_figure(ctl, tmp_path / "x.png", options)


def test_unknown_format(ctl, tmp_path):
    with pytest.raises(ex.ExportError, match="Unknown figure format"):
        ex.export_figure(ctl, tmp_path / "x.jpg")


def test_csv_has_plotted_columns_and_rows(ctl, tmp_path):
    fc = ctl.formula
    fc.set_formula(r"2 y")
    fc.add_column("double", "V")
    fc.set_formula(r"y = a \exp(-\frac{(x - b)^2}{2 s^2}) + c")
    for n, v in dict(a=2, b=0, s=1, c=0.5).items():
        fc.set_param(n, v)
    fc.show_curve = True
    ctl.fit.set_range(-3, 3)
    ctl.fit.show_residuals = True
    assert ctl.fit.run().ok
    (out,) = ex.export_csv(ctl, tmp_path / "data.csv")
    lines = out.read_text().splitlines()
    assert lines[0].startswith("# PlotLab export of")
    assert any(line.startswith("# Formula (latex): y = a") for line in lines)
    assert any("Fit of signal (V)" in line for line in lines)
    table = pd.read_csv(out, comment="#")
    assert list(table.columns) == [
        "x (mm)",
        "signal (V)",
        "noise (V)",
        "double (V)",
        r"Formula: y = a \exp(-\frac{(x - b)^2}{2 s^2}) + c",
        "Fit: signal (V)",
        "Fit residual",
    ]
    assert len(table) == 120
    inside = (table["x (mm)"] >= -3) & (table["x (mm)"] <= 3)
    assert table.loc[inside, "Fit: signal (V)"].notna().all()
    assert table.loc[~inside, "Fit: signal (V)"].isna().all()
    assert table["double (V)"].to_numpy() == pytest.approx(2 * table["signal (V)"].to_numpy())


def test_csv_semicolon_decimal_comma_no_comment(ctl, tmp_path):
    (out,) = ex.export_csv(ctl, tmp_path / "d.csv", ex.CsvOptions(";", ",", False))
    text = out.read_text()
    assert not text.startswith("#")
    table = pd.read_csv(out, sep=";", decimal=",")
    assert list(table.columns) == ["x (mm)", "signal (V)", "noise (V)"]
    assert table["x (mm)"].iloc[0] == -5.0 and "-5,0" in text


def test_csv_option_checks(ctl, tmp_path):
    with pytest.raises(ex.ExportError, match="must differ"):
        ex.export_csv(ctl, tmp_path / "d.csv", ex.CsvOptions(",", ","))


def test_csv_row_number_and_dates(tmp_path, fx):
    c = PlotController(PresetStore(tmp_path / "presets.json"))
    c.open(fx("daily_prices.parquet"))
    (out,) = ex.export_csv(c, tmp_path / "p.csv")
    table = pd.read_csv(out, comment="#")
    assert list(table.columns) == ["datetime_utc", "price_eur_mwh"]
    assert table["datetime_utc"].iloc[0] == "2020-01-01 00:00:00+00:00"  # zone written
    c.update_spec(x=None)
    table = pd.read_csv(ex.export_csv(c, tmp_path / "r.csv")[0], comment="#")
    assert table.columns[0] == "Row" and table["Row"].tolist()[:3] == [1, 2, 3]


def test_fit_report(ctl, tmp_path):
    with pytest.raises(ex.ExportError, match="press Fit first"):
        ex.export_fit_report(ctl, tmp_path / "f.txt")
    ctl.formula.set_formula(r"y = a \exp(-\frac{(x - b)^2}{2 s^2}) + c")
    ctl.fit.set_fitted("c", False)
    ctl.fit.set_bounds("a", 0, 10)
    ctl.fit.set_range(-4, 4)
    ctl.formula.set_param("c", 1)
    r = ctl.fit.run()
    assert r.ok
    txt = ex.export_fit_report(ctl, tmp_path / "f.txt").read_text()
    assert "R2" in txt and "RMSE" in txt and "range (X)" in txt and "no (fixed)" in txt
    assert "bounds of a" in txt
    rows = (tmp_path / "f.csv").write_text("") or ex.export_fit_report(ctl, tmp_path / "f.csv")
    table = pd.read_csv(rows, nrows=4)
    assert list(table.columns) == ["parameter", "value", "standard error", "fitted"]
    assert table.set_index("parameter").loc["a", "value"] == pytest.approx(r.values["a"])
    assert table.set_index("parameter").loc["c", "fitted"] == "no (fixed)"


def test_formula_on_a_dense_grid_as_second_file(ctl, tmp_path):
    fc = ctl.formula
    fc.set_formula(r"y = a x^2")
    fc.set_param("a", 2)
    fc.grid_points = 7
    options = ex.CsvOptions(";", ",", True, formula_grid=True)
    main, grid = ex.export_csv(ctl, tmp_path / "d.csv", options)
    assert grid.name == "d_formula_grid.csv"
    text = grid.read_text()
    assert "# Formula (latex): y = a x^2" in text and "on 7 evenly spaced X values" in text
    table = pd.read_csv(grid, sep=";", decimal=",", comment="#")
    assert list(table.columns) == ["x (mm)", "Formula: y = a x^2"]
    assert table["x (mm)"].tolist() == pytest.approx(np.linspace(-5, 5, 7))
    assert table.iloc[:, 1].tolist() == pytest.approx(2 * np.linspace(-5, 5, 7) ** 2)
    assert len(pd.read_csv(main, sep=";", decimal=",", comment="#")) == 120


def test_dense_grid_refused_without_formula_or_with_other_columns(ctl, tmp_path):
    options = ex.CsvOptions(formula_grid=True)
    with pytest.raises(ex.ExportError, match="no formula"):
        ex.export_csv(ctl, tmp_path / "a.csv", options)
    ctl.formula.set_alias("noise (V)", "n")
    ctl.formula.set_formula(r"x + n")
    with pytest.raises(ex.ExportError, match="cannot be written on a grid"):
        ex.export_csv(ctl, tmp_path / "b.csv", options)
    assert not (tmp_path / "b.csv").exists()  # nothing half-written


def test_dense_grid_with_zoned_dates(tmp_path, fx):
    c = PlotController(PresetStore(tmp_path / "presets.json"))
    c.open(fx("daily_prices.parquet"))
    c.formula.set_formula(r"\operatorname{weekday}(x)")
    c.formula.grid_points = 3
    _, grid = ex.export_csv(c, tmp_path / "p.csv", ex.CsvOptions(formula_grid=True))
    table = pd.read_csv(grid, comment="#")
    assert table.iloc[0, 0] == "2020-01-01 00:00:00+00:00" and len(table) == 3
