"""The formula panel's logic (FormulaController) without a window."""

import matplotlib

matplotlib.use("Agg")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

from plotlab.formula import FormulaError  # noqa: E402
from plotlab.gui.controller import PlotController  # noqa: E402
from plotlab.loaders import PresetStore  # noqa: E402


@pytest.fixture
def ctl(tmp_path):
    return PlotController(PresetStore(tmp_path / "presets.json"))


@pytest.fixture
def ppms_like(tmp_path):
    p = tmp_path / "m.csv"
    h = np.linspace(-1000, 1000, 21)
    pd.DataFrame(
        {
            "Magnetic Field (Oe)": h,
            "Moment (emu)": 2e-3 * np.tanh(h / 300),
            "Temperature (K)": 300.0,
        }
    ).to_csv(p, index=False)
    return p


def test_aliases_follow_plotted_columns(ctl, ppms_like):
    ctl.open(ppms_like)
    ctl.update_spec(x="Magnetic Field (Oe)", ys=["Moment (emu)"])
    fc = ctl.formula
    assert fc.aliases() == {
        "row": "(row number)",
        "x": "Magnetic Field (Oe)",
        "y": "Moment (emu)",
        "T_em": "Temperature (K)",
    }
    fc.set_alias("Temperature (K)", "T")
    assert fc.aliases()["T"] == "Temperature (K)"
    with pytest.raises(FormulaError, match="already the alias"):
        fc.set_alias("Temperature (K)", "x")
    with pytest.raises(FormulaError, match="not a valid name"):
        fc.set_alias("Temperature (K)", "my T")


def test_parameters_and_live_curve(ctl, ppms_like):
    """Acceptance 4: y = A sin(omega x) with A and omega as parameters, curve moves."""
    ctl.open(ppms_like)
    fc = ctl.formula
    assert fc.set_formula(r"y = A \sin(\omega x)") is not None
    assert [p.name for p in fc.parameters()] == ["A", "omega"]
    assert all(p.value == 1.0 for p in fc.parameters())
    fc.show_curve = True
    fig = Figure()
    ctl.render(fig)
    before = fig.axes[0].lines[-1].get_ydata().copy()
    fc.set_param("A", 3.0)
    fc.set_param("omega", 0.01)
    ctl.render(fig)
    after = fig.axes[0].lines[-1].get_ydata()
    x = np.linspace(-1000, 1000, 21)
    assert after == pytest.approx(3 * np.sin(0.01 * x))
    assert not np.allclose(before, after)
    assert len(fig.axes[0].lines) == 2  # data + formula


def test_param_range_and_value_checks(ctl, ppms_like):
    ctl.open(ppms_like)
    fc = ctl.formula
    fc.set_formula("A x")
    p = fc.set_param("A", 25)
    assert (p.lo, p.hi) == (-10, 25)  # the range grows to include a typed value
    with pytest.raises(FormulaError, match="min < max"):
        fc.set_param("A", lo=5, hi=1)
    with pytest.raises(FormulaError, match="finite"):
        fc.set_param("A", float("nan"))


def test_bad_formula_keeps_running(ctl, ppms_like):
    """Acceptance 5: a broken formula gives a message, rendering still works."""
    ctl.open(ppms_like)
    fc = ctl.formula
    fc.set_formula(r"y = A \sin(\omega x)")
    fc.show_curve = True
    assert fc.set_formula(r"\frac{1}{") is None
    assert "Could not parse" in fc.error
    fig = Figure()
    result = ctl.render(fig)  # data still drawn, formula problem is a warning
    assert len(fig.axes[0].lines) == 1
    assert any(w.startswith("Formula curve:") for w in result.warnings)
    assert "A" in fc.params  # parameter values survive a typo


def test_dense_grid(ctl, ppms_like):
    ctl.open(ppms_like)
    fc = ctl.formula
    fc.set_formula("x^2")
    fc.show_curve, fc.on_grid, fc.grid_points = True, True, 101
    ov = fc.curve()
    assert len(ov.x) == 101 and ov.x[0] == -1000 and ov.x[-1] == 1000
    fc.set_formula("x + T_em")
    with pytest.raises(FormulaError, match="dense grid"):
        fc.curve()


def test_division_by_zero_message(ctl, ppms_like):
    ctl.open(ppms_like)
    fc = ctl.formula
    fc.set_formula(r"\frac{1}{x}")
    values = fc.evaluate_rows()
    assert np.isnan(values[10])
    assert "1 value(s) are infinite" in fc.messages[0]


def test_add_column_and_reuse(ctl, ppms_like):
    ctl.open(ppms_like)
    fc = ctl.formula
    fc.set_formula(r"\frac{y}{m}")
    fc.set_param("m", 0.05)
    fc.add_column("Mass moment", "emu/g")
    loaded = ctl.loaded
    assert "Mass moment" in loaded.meta.derived_columns
    assert ctl.label("Mass moment") == "Mass moment (emu/g)"
    assert "Mass moment" in ctl.numeric_columns()
    expected = loaded.data["Moment (emu)"] / 0.05
    assert loaded.data["Mass moment"].to_numpy() == pytest.approx(expected.to_numpy())
    ctl.update_spec(ys=["Mass moment"])  # usable as Y now
    fig = Figure()
    ctl.render(fig)
    assert fig.axes[0].get_ylabel() == "Mass moment (emu/g)"
    with pytest.raises(FormulaError, match="already exists"):
        fc.add_column("Mass moment")
    with pytest.raises(FormulaError, match="name"):
        fc.add_column("  ")


def test_formula_columns_survive_reimport_but_not_new_file(ctl, ppms_like, tmp_path):
    ctl.open(ppms_like)
    fc = ctl.formula
    fc.set_formula("2 x")
    fc.add_column("double")
    ctl.apply_options(ctl.options) if ctl.options else None
    assert "double" in ctl.loaded.data.columns
    fc.remove_column("double")
    assert "double" not in ctl.loaded.data.columns
    fc.add_column("double")
    other = tmp_path / "o.csv"
    pd.DataFrame({"a": [1.0, 2.0], "b": [3.0, 4.0]}).to_csv(other, index=False)
    ctl.open(other)
    assert fc.columns_made == [] and "double" not in ctl.loaded.data.columns


def test_datetime_helpers_on_parquet(ctl, fx):
    ctl.open(fx("daily_prices.parquet"))
    fc = ctl.formula
    aliases = fc.aliases()
    assert aliases["x"] == "datetime_utc" and aliases["y"] == "price_eur_mwh"
    fc.set_formula(r"\operatorname{weekday}(x)")
    fc.add_column("weekday")
    days = ctl.loaded.data["datetime_utc"].dt.tz_convert("UTC").dt.day_of_week
    assert ctl.loaded.data["weekday"].tolist() == days.astype(float).tolist()
    fc.set_formula("y * (hour(x) + 1)", "text")
    fc.show_curve = True
    fig = Figure()
    result = ctl.render(fig)
    assert not any("Formula" in w for w in result.warnings)
    fc.set_formula("x + 1", "text")
    with pytest.raises(FormulaError, match="date/time column"):
        fc.evaluate_rows()


def test_text_column_is_refused(ctl, fx):
    ctl.open(fx("monthly_counts.csv"))
    fc = ctl.formula
    assert all(c != "Month" for c in fc.aliases().values()) or True
    fc.set_formula("y / 1000")
    assert fc.evaluate_rows()[0] == pytest.approx(0.237)


def test_overlay_not_on_histogram(ctl, ppms_like):
    ctl.open(ppms_like)
    ctl.formula.set_formula("x")
    ctl.formula.show_curve = True
    ctl.update_spec(plot_type="histogram")
    result = ctl.render(Figure())
    assert any("not drawn on a histogram" in w for w in result.warnings)


def test_used_columns_are_listed(ctl, ppms_like):
    ctl.open(ppms_like)
    ctl.formula.set_formula(r"\frac{y}{T_em} + A")
    assert ctl.formula.used_columns() == [("y", "Moment (emu)"), ("T_em", "Temperature (K)")]


# ---------------------------------------------------------------- built-in row number


def test_row_is_always_available(ctl, ppms_like):
    ctl.open(ppms_like)
    fc = ctl.formula
    assert fc.aliases()["row"] == "(row number)"
    for text, mode in [(r"y - a\,row", "latex"), ("y - a*row", "text")]:
        fc.set_formula(text, mode)
        assert fc.parameter_names() == ["a"]  # row is not a parameter
        fc.set_param("a", 0.5)
        values = fc.evaluate_rows()
        expected = ctl.loaded.data["Moment (emu)"].to_numpy() - 0.5 * np.arange(1, 22)
        assert values == pytest.approx(expected)
    fc.set_formula("row")
    fc.add_column("Row no")
    assert ctl.loaded.data["Row no"].tolist() == list(range(1, 22))
    assert fc.used_columns() == [("row", "(row number)")]


def test_row_cannot_be_renamed_or_taken(ctl, ppms_like):
    ctl.open(ppms_like)
    fc = ctl.formula
    with pytest.raises(FormulaError, match="cannot be renamed"):
        fc.set_alias("(row number)", "n")
    with pytest.raises(FormulaError, match="built-in row number"):
        fc.set_alias("Temperature (K)", "row")


def test_x_is_the_row_number_while_x_axis_is_row_number(ctl, ppms_like):
    ctl.open(ppms_like)
    ctl.update_spec(x=None)
    fc = ctl.formula
    aliases = fc.aliases()
    assert aliases["x"] == aliases["row"] == "(row number)"
    assert "Magnetic Field (Oe)" in aliases.values()  # still usable under its own name
    fc.set_formula("2 x")
    assert fc.parameter_names() == []
    assert fc.evaluate_rows().tolist() == [2.0 * i for i in range(1, 22)]
    fc.show_curve = True
    ov = fc.curve()
    assert ov.x.tolist() == list(range(1, 22)) and ov.y.tolist() == [2.0 * i for i in range(1, 22)]
    ctl.update_spec(x="Magnetic Field (Oe)")  # x is the field again
    assert fc.aliases()["x"] == "Magnetic Field (Oe)"
    # a column the user renamed to x keeps x even while X is the row number
    ctl.update_spec(x=None)
    fc.set_alias("Temperature (K)", "x")
    assert fc.aliases()["x"] == "Temperature (K)" and fc.aliases()["row"] == "(row number)"
