"""plotlab.fit and the Fit tab logic (FitController), without a window."""

import matplotlib

matplotlib.use("Agg")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

from plotlab.fit import fit  # noqa: E402
from plotlab.formula import FormulaError, parse  # noqa: E402
from plotlab.gui.controller import PlotController  # noqa: E402
from plotlab.loaders import PresetStore  # noqa: E402

RNG = np.random.default_rng(1)
X = np.linspace(0, 10, 200)
Y = 2.5 * np.sin(1.3 * X) + 0.5 + RNG.normal(0, 0.05, X.size)
SINE = parse(r"y = A \sin(\omega x) + c")


def test_fit_recovers_parameters():
    r = fit(SINE, {"x": X}, Y, {"A": 2, "omega": 1.25, "c": 0}, ["A", "omega", "c"])
    assert r.ok, r.message
    assert r.values["A"] == pytest.approx(2.5, abs=0.02)
    assert r.values["omega"] == pytest.approx(1.3, abs=0.002)
    assert r.values["c"] == pytest.approx(0.5, abs=0.01)
    assert all(0 < r.stderr[n] < 0.02 for n in ("A", "omega", "c"))
    assert r.r_squared > 0.999 and r.rmse == pytest.approx(0.05, abs=0.01)
    assert r.n_points == 200 and r.warnings == []
    assert np.allclose(r.residuals, Y - r.y_fit)


def test_fixed_parameters_range_and_bounds():
    r = fit(SINE, {"x": X}, Y, {"A": 2, "omega": 1.3, "c": 0}, ["A", "c"], mask=X < 5)
    assert r.ok and r.fitted == ("A", "c") and r.values["omega"] == 1.3
    assert r.n_points == int((X < 5).sum()) and np.isnan(r.y_fit[X >= 5]).all()
    r = fit(SINE, {"x": X}, Y, {"A": 2, "omega": 1.25, "c": 0}, ["A", "omega"], {"A": (0, 2.2)})
    assert r.ok and r.values["A"] <= 2.2 + 1e-12


def test_nan_rows_are_left_out():
    y = Y.copy()
    y[:10] = np.nan
    r = fit(SINE, {"x": X}, y, {"A": 2, "omega": 1.25, "c": 0}, ["A", "omega", "c"])
    assert r.ok and r.n_points == 190


@pytest.mark.parametrize(
    "formula, params, names, bounds, message",
    [
        (SINE, {"A": 2, "omega": 1, "c": 0}, [], None, "at least one parameter"),
        (SINE, {"A": 5, "omega": 1, "c": 0}, ["A"], {"A": (0, 3)}, "outside its bounds"),
        (SINE, {"A": 2, "omega": 1, "c": 0}, ["A"], {"A": (3, 0)}, "min < max"),
        (parse(r"A \exp(B x)"), {"A": 1, "B": 500}, ["A", "B"], None, "undefined"),
        (parse(r"\ln(x - A)"), {"A": 1}, ["A"], None, "undefined"),
        (SINE, {"A": 2, "omega": 1}, ["A"], None, "No value for c"),
    ],
)
def test_failed_fits_give_messages(formula, params, names, bounds, message):
    r = fit(formula, {"x": X}, Y, params, names, bounds)
    assert not r.ok and message in r.message


def test_too_few_points():
    r = fit(SINE, {"x": X}, Y, {"A": 2, "omega": 1, "c": 0}, ["A", "omega", "c"], mask=X < 0.1)
    assert not r.ok and "usable data point" in r.message


def test_not_converging(monkeypatch):
    import plotlab.fit as fit_mod

    monkeypatch.setattr(fit_mod, "MAX_EVALUATIONS", 3)
    r = fit(SINE, {"x": X}, Y, {"A": 1, "omega": 1, "c": 0}, ["A", "omega", "c"])
    assert not r.ok and "did not converge" in r.message


def test_dependent_parameters_warn():
    r = fit(parse("A + B C"), {"x": X}, Y, {"A": 1, "B": 1, "C": 1}, ["A", "B", "C"])
    assert r.ok and "standard errors could not be estimated" in r.warnings[0]


# ---------------------------------------------------------------- FitController


@pytest.fixture
def ctl(tmp_path):
    p = tmp_path / "sine.csv"
    pd.DataFrame({"t (s)": X, "signal (V)": Y, "other": X * 0 + 1}).to_csv(p, index=False)
    c = PlotController(PresetStore(tmp_path / "presets.json"))
    c.open(p)
    c.update_spec(x="t (s)", ys=["signal (V)"])
    return c


def test_controller_fit_curve_and_residuals(ctl):
    fc = ctl.formula
    fc.set_formula(r"y = A \sin(\omega x) + c")
    fc.set_param("omega", 1.25)
    r = ctl.fit.run()
    assert r.ok and ctl.fit.target == "signal (V)"
    assert r.values["omega"] == pytest.approx(1.3, abs=0.002)
    ctl.fit.show_residuals = True
    fig = Figure()
    ctl.render(fig)
    ax, rax = fig.axes
    fit_line = [ln for ln in ax.lines if ln.get_label() == "fit: signal (V)"]
    assert len(fit_line) == 1 and len(fit_line[0].get_xdata()) == fc.grid_points
    assert rax.get_ylabel() == "Residual" and len(rax.lines[0].get_xdata()) == 200
    assert rax.get_xlabel() == "t (s)" and ax.get_xlabel() == ""
    ctl.fit.apply_values()
    assert fc.params["omega"].value == pytest.approx(r.values["omega"])
    fc.set_formula(r"y = A \cos(\omega x)")  # another formula: the old fit is not drawn
    assert ctl.fit.current_result() is None
    ctl.render(fig)
    assert len(fig.axes) == 1


def test_controller_fixed_bounds_and_range(ctl):
    fc, ft = ctl.formula, ctl.fit
    fc.set_formula(r"A \sin(\omega x) + c")
    fc.set_param("omega", 1.3)
    ft.set_fitted("omega", False)
    ft.set_bounds("A", 0, 2.0)
    ft.set_range("2", "6,5")  # decimal comma accepted
    assert ft.range_text() == ("2", "6.5")
    r = ft.run()
    assert r.ok and r.fitted == ("A", "c") and r.values["A"] == pytest.approx(2.0)
    assert r.n_points == int(((X >= 2) & (X <= 6.5)).sum())
    ft.range_from_view((8.0, 3.0))
    assert ft.x_range == (3.0, 8.0)
    with pytest.raises(FormulaError, match="min < max"):
        ft.set_bounds("A", 1, 1)
    with pytest.raises(FormulaError, match="X min < X max"):
        ft.set_range(5, 1)
    with pytest.raises(FormulaError, match="not a number"):
        ft.set_range("abc", None)


def test_controller_fit_errors(ctl):
    ft = ctl.fit
    assert not ft.run().ok  # no formula
    ctl.formula.set_formula("A y")
    r = ft.run()
    assert not r.ok and "the column being fitted" in r.message
    ctl.formula.set_formula("other = A x")  # target from the left side of '='
    ctl.formula.set_alias("other", "other")
    ctl.formula.set_formula("other = A x")
    assert ft.target_column() == "other"


def test_fit_on_date_x(fx, tmp_path):
    c = PlotController(PresetStore(tmp_path / "presets.json"))
    c.open(fx("daily_prices.parquet"))
    c.formula.set_formula(r"a + b \operatorname{weekday}(x)")
    import matplotlib.dates as mdates

    view = mdates.date2num(pd.to_datetime(["2020-01-05", "2020-02-10"]).to_pydatetime())
    c.fit.range_from_view(tuple(view))  # the plot's X limits are matplotlib date numbers
    lo, hi = c.fit.x_range
    assert isinstance(lo, np.datetime64) and str(lo).startswith("2020-01-05")
    r = c.fit.run()
    assert r.ok, r.message
    c.fit.show_residuals = True
    fig = Figure()
    result = c.render(fig)
    assert len(fig.axes) == 2 and not any("Formula" in w for w in result.warnings)
    assert r.n_points == 37
    c.fit.set_range("2020-01-01", "2020-01-10 12:00")
    assert c.fit.range_text() == ("2020-01-01 00:00:00", "2020-01-10 12:00:00")


# ---------------------------------------------------------------- fit range by rows


@pytest.fixture
def loop(tmp_path):
    """A hysteresis loop: field down from +5000 to -5000, then up again."""
    h = np.concatenate([np.linspace(5000, -5000, 101), np.linspace(-5000, 5000, 101)])
    branch = np.r_[np.full(101, -1.0), np.full(101, 1.0)]  # down: Hc = -1000, up: +1000
    m = 8 * np.tanh((h - branch * 1000) / 800)
    p = tmp_path / "loop.csv"
    pd.DataFrame({"Field (Oe)": h, "Moment (emu)": m}).to_csv(p, index=False)
    c = PlotController(PresetStore(tmp_path / "presets.json"))
    c.open(p)
    c.update_spec(x="Field (Oe)", ys=["Moment (emu)"])
    c.formula.set_formula(r"y = M_{sat} \tanh(\frac{x - H_c}{H_0})")
    c.formula.set_param("M_sat", 7)
    c.formula.set_param("H_0", 500)
    return c


def test_fit_one_branch_by_rows(loop):
    ft = loop.fit
    ft.set_range_by("rows")
    ft.set_row_range("102", "202")  # the up sweep
    assert ft.range_text() == ("102", "202")
    assert ft.range_summary().startswith("Rows 102 to 202 of 202; X from -5000 to 5000")
    r = ft.run()
    assert r.ok and r.n_points == 101
    assert r.values["H_c"] == pytest.approx(1000, abs=1) and r.r_squared > 0.9999
    ft.set_row_range(1, 101)  # the down sweep
    assert ft.run().values["H_c"] == pytest.approx(-1000, abs=1)
    # the same X range holds both branches: a much worse fit
    ft.set_range_by("x")
    ft.set_range(-5000, 5000)
    assert ft.run().r_squared < 0.95


def test_row_range_checks_and_zoom(loop):
    ft = loop.fit
    ft.set_range_by("rows")
    with pytest.raises(FormulaError, match="first row <= last row"):
        ft.set_row_range(50, 10)
    with pytest.raises(FormulaError, match="only 202 rows"):
        ft.set_row_range(1, 500)
    for bad in ("0", "1.5", "abc"):
        with pytest.raises(FormulaError, match="not a row number"):
            ft.set_row_range(bad, None)
    with pytest.raises(FormulaError, match="row number"):
        ft.range_from_view((10.0, 50.0))  # X is the field, not the row number
    loop.update_spec(x=None)
    ft.range_from_view((101.4, 250.0))
    assert ft.row_range == (102, 202)
    loop.update_spec(x="Field (Oe)")  # the rows stay chosen when X is changed back
    loop.formula.refresh()
    assert ft.row_range == (102, 202) and ft.run().n_points == 101
    ft.set_row_range("", "")
    assert ft.row_range == (None, None) and ft.run().n_points == 202
    ft.set_range_by("x")  # switching back uses the X range again
    assert ft.range_text() == ("", "")


def test_fit_with_row_and_x_as_row_number(loop):
    loop.update_spec(x=None)  # X = row number: x and row both mean the row
    loop.formula.set_formula("y = a + b x")
    ft = loop.fit
    ft.set_range_by("rows")
    ft.set_row_range(1, 50)
    r = ft.run()
    assert r.ok and r.n_points == 50
    fig = Figure()
    loop.render(fig)
    assert any(line.get_label() == "fit: Moment (emu)" for line in fig.axes[0].lines)
    loop.formula.set_formula("row = a x")
    r = ft.run()
    assert not r.ok and "row number cannot be fitted" in r.message
