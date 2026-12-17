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


# ---------------------------------------------------------------- several datasets


@pytest.fixture
def plot3(tmp_path, fx):
    c = PlotController(PresetStore(tmp_path / "presets.json"))
    x = np.linspace(0, 10, 30)
    files = []
    for i in range(3):
        p = tmp_path / f"run {i + 1}.csv"
        pd.DataFrame({"t (s)": x, "U (V)": (i + 1) * x + 1, "dU (V)": 0.1}).to_csv(p, index=False)
        files.append(p)
    c.open(files[0])
    c.update_spec(yerr="dU (V)")
    c.formula.set_formula("y = k x + d")
    c.formula.show_curve = True
    c.fit.set_range(2, 8)
    assert c.fit.run().ok
    for p in files[1:]:
        c.add_file(p)
    c.set_display(2, name="third/run")
    c.formula.set_formula("y = k x")  # dataset 3's own formula
    assert c.fit.run().ok
    return c, files


def test_png_draws_all_datasets(plot3, tmp_path):
    c, _ = plot3
    fig = ex.export_figure_object(c, ex.FigureOptions())
    texts = [t.get_text() for t in fig.axes[0].get_legend().get_texts()]
    assert texts[:3] == ["run 1.csv", "run 2.csv", "third/run"]
    out = ex.export_figure(c, tmp_path / "all.png", ex.FigureOptions(8, 5, "cm", 100))
    with Image.open(out) as im:
        assert im.size == (315, 197)


def test_one_csv_per_dataset(plot3, tmp_path):
    c, _ = plot3
    folder = tmp_path / "out"
    folder.mkdir()
    written = ex.export_data(c, folder, ex.CsvOptions(datasets="each", formula_grid=True))
    names = [p.name for p in written]
    assert names == [
        "run 1.csv",
        "run 1_formula_grid.csv",
        "run 2.csv",
        "third_run.csv",
        "third_run_formula_grid.csv",
    ]
    first = pd.read_csv(folder / "run 1.csv", comment="#")
    assert list(first.columns) == [
        "t (s)",
        "U (V)",
        "dU (V)",
        "Formula: y = k x + d",
        "Fit: U (V)",
    ]
    assert len(first) == 30
    third = pd.read_csv(folder / "third_run.csv", comment="#")
    assert list(third.columns) == ["t (s)", "U (V)", "Fit: U (V)"]  # its curve is off
    k = c.datasets[2].fit.current_result().values["k"]
    assert third["Fit: U (V)"].to_numpy() == pytest.approx(k * third["t (s)"].to_numpy())
    second = pd.read_csv(folder / "run 2.csv", comment="#")
    assert list(second.columns) == ["t (s)", "U (V)"]
    with pytest.raises(ex.ExportError, match="not a folder"):
        ex.export_data(c, folder / "run 1.csv", ex.CsvOptions(datasets="each"))


def test_long_form_csv(plot3, tmp_path):
    c, _ = plot3
    c.set_display(1, visible=False)  # hidden datasets are not exported
    (out,) = ex.export_data(c, tmp_path / "long.csv", ex.CsvOptions(datasets="long"))
    table = pd.read_csv(out, comment="#")
    assert list(table.columns) == [
        "dataset",
        "x column",
        "x",
        "y column",
        "y",
        "y error",
        "formula",
        "fit",
    ]
    assert len(table) == 60
    assert table["dataset"].unique().tolist() == ["run 1.csv", "third/run"]
    assert table["x column"].unique().tolist() == ["t (s)"]
    first = table[table["dataset"] == "run 1.csv"]
    assert first["y error"].eq(0.1).all() and first["fit"].notna().sum() == 18  # t from 2 to 8
    third = table[table["dataset"] == "third/run"]
    assert third["y error"].isna().all() and third["fit"].notna().all()
    assert "# Dataset 'third/run'" in out.read_text()


def test_active_only_export(plot3, tmp_path):
    c, _ = plot3
    c.set_active(1)
    (out,) = ex.export_data(c, tmp_path / "a.csv", ex.CsvOptions(datasets="active"))
    assert "run 2.csv" in out.read_text().splitlines()[0]


def test_fit_report_has_a_section_per_dataset(plot3, tmp_path):
    c, _ = plot3
    text = ex.export_fit_report(c, tmp_path / "fits.txt").read_text()
    assert text.count("== Dataset:") == 2
    assert "== Dataset: run 1.csv ==" in text and "== Dataset: third/run ==" in text
    assert "run 2.csv" not in text  # no fit there
    rows = (tmp_path / "fits.csv").write_text("") or ex.export_fit_report(c, tmp_path / "fits.csv")
    lines = rows.read_text().splitlines()
    assert lines[0] == "dataset,run 1.csv" and "dataset,third/run" in lines
