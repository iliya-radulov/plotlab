"""Sessions (plotlab.session): save -> load round trips and the error cases, no window."""

import matplotlib

matplotlib.use("Agg")

import json  # noqa: E402
import shutil  # noqa: E402

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402

from plotlab import session as sess  # noqa: E402
from plotlab.gui.controller import PlotController  # noqa: E402
from plotlab.loaders import PresetStore  # noqa: E402


def new_ctl(tmp_path):
    return PlotController(PresetStore(tmp_path / "presets.json"))


def roundtrip(ctl, tmp_path, name="s"):
    """Save, read back into a fresh controller; returns (controller, warnings, path)."""
    path = sess.save_session(ctl, tmp_path / name)
    state = sess.read_session(path)
    data = sess.find_data_file(state, path)
    other = new_ctl(tmp_path)
    restored = sess.apply_session(other, state, data)
    return other, restored.warnings, path


def assert_same(a, b):
    assert sess.fingerprint(a) == sess.fingerprint(b)
    pd.testing.assert_frame_equal(a.loaded.data, b.loaded.data)


# ---------------------------------------------------------------- round trips


def test_roundtrip_xy_with_import_options_formula_column_and_fit(tmp_path, fx):
    data = tmp_path / "xrd_pattern.xy"
    shutil.copy(fx("xrd_pattern.xy"), data)
    c = new_ctl(tmp_path)
    c.open(data)
    c.apply_options(c.options.with_changes(column_names=("2theta (deg)", "I (counts)")))
    c.update_spec(x="2theta (deg)", ys=["I (counts)"], plot_type="line+markers", title="XRD")
    c.update_spec(ylog=True, xlim=(5.1, 5.6), grid=False, xlabel="2θ", ylabel="Intensity")
    fc = c.formula
    fc.set_formula(r"y = a \exp(-\frac{(x - b)^2}{2 s^2}) + c")
    for name, value in dict(a=300, b=5.4, s=0.1, c=950).items():
        fc.set_param(name, value, lo=-2000, hi=2000)
    fc.show_curve, fc.on_grid, fc.grid_points = True, True, 333
    fc.add_column("Background corrected", "counts")
    c.fit.set_fitted("c", False)
    c.fit.set_bounds("s", 0.01, 1)
    c.fit.set_range(5.1, 5.6)
    c.fit.show_residuals = True
    assert c.fit.run().ok

    d, warnings, path = roundtrip(c, tmp_path)
    assert warnings == []
    assert_same(c, d)
    assert d.options.column_names == ("2theta (deg)", "I (counts)")
    assert d.spec == c.spec
    assert d.formula.text == fc.text and d.formula.grid_points == 333
    assert [p.value for p in d.formula.parameters()] == [p.value for p in fc.parameters()]
    assert d.fit.fixed == {"c"} and d.fit.bounds["s"] == (0.01, 1.0)
    assert d.fit.x_range == (5.1, 5.6)
    r1, r2 = c.fit.current_result(), d.fit.current_result()
    assert r2 is not None and r2.values == pytest.approx(r1.values)
    assert r2.r_squared == pytest.approx(r1.r_squared)
    # the file holds definitions and results, never the data
    text = path.read_text()
    saved = json.loads(text)
    assert saved["version"] == 1 and saved["data"]["relative"] == "xrd_pattern.xy"
    assert "816" not in text  # a value from the file
    assert saved["fit"]["result"]["r_squared"] == pytest.approx(r1.r_squared)
    assert saved["formula"]["columns"][0]["name"] == "Background corrected"


def test_roundtrip_ppms_hidden_columns_errors_and_aliases(tmp_path, fx):
    c = new_ctl(tmp_path)
    c.open(fx("ppms_loop.dat"))
    c.apply_options(c.options, hidden=("Comment", "Transport Action"))
    c.set_show_empty(False)
    c.update_spec(
        x="Magnetic Field (Oe)", ys=["Moment (emu)"], yerr="M. Std. Err. (emu)", plot_type="scatter"
    )
    c.update_spec(ylim=(-1.0, 1.0), xlog=False, legend=False)
    fc = c.formula
    fc.set_alias("Temperature (K)", "T")
    fc.set_formula(r"\frac{y}{m}")
    fc.set_param("m", 0.05)
    fc.add_column("Mass moment", "emu/g")
    fc.set_formula(r"y = \chi x + M_0")
    c.fit.set_range_by("rows")
    c.fit.set_row_range(5, 40)
    assert c.fit.run().ok

    d, warnings, _ = roundtrip(c, tmp_path)
    assert warnings == []
    assert_same(c, d)
    assert d.hidden == ("Comment", "Transport Action")
    assert d.formula.aliases()["T"] == "Temperature (K)"
    assert d.loaded.unit("Mass moment") == "emu/g"
    assert "Mass moment" in d.loaded.meta.derived_columns
    assert d.fit.range_by == "rows" and d.fit.row_range == (5, 40)


def test_roundtrip_sps_log(tmp_path, fx):
    c = new_ctl(tmp_path)
    c.open(fx("sps_log.csv"))
    c.update_spec(x="Process time (s)", ys=["AV Pyro top", "AV Force"], plot_type="line")
    d, warnings, _ = roundtrip(c, tmp_path)
    assert warnings == []
    assert_same(c, d)
    assert d.options == c.options and d.options.decimal == ","


def test_roundtrip_parquet_with_date_formula_and_fit(tmp_path, fx):
    c = new_ctl(tmp_path)
    c.open(fx("daily_prices.parquet"))
    fc = c.formula
    fc.set_formula(r"\operatorname{dayofyear}(x)")
    fc.add_column("Day of year")
    fc.set_formula(r"y = a + b \operatorname{weekday}(x)")
    fc.show_curve = True
    c.fit.set_range("2020-01-03", "2020-02-10")
    assert c.fit.run().ok

    d, warnings, _ = roundtrip(c, tmp_path)
    assert warnings == []
    assert_same(c, d)
    assert isinstance(d.fit.x_range[0], np.datetime64)
    assert str(d.fit.x_range[0]).startswith("2020-01-03")
    assert d.fit.current_result().values == pytest.approx(c.fit.current_result().values)


# ---------------------------------------------------------------- data file moved, missing, changed


@pytest.fixture
def csv_session(tmp_path):
    folder = tmp_path / "project"
    folder.mkdir()
    data = folder / "m.csv"
    x = np.linspace(0, 10, 30)
    pd.DataFrame({"x (s)": x, "a (V)": 2 * x + 1, "b (V)": x**2}).to_csv(data, index=False)
    c = new_ctl(tmp_path)
    c.open(data)
    c.update_spec(x="x (s)", ys=["a (V)", "b (V)"], yerr="b (V)")
    c.formula.set_alias("b (V)", "B")
    c.formula.set_formula("y = k x + B")
    c.formula.add_column("sum", "V")
    c.update_spec(ys=["a (V)", "sum"])
    assert c.fit.run().ok
    path = sess.save_session(c, folder / "work.plotlab.json")
    return c, path, data


def test_moved_together_found_by_relative_path(csv_session, tmp_path):
    _, path, _ = csv_session
    moved = tmp_path / "elsewhere"
    shutil.move(path.parent, moved)
    state = sess.read_session(moved / path.name)
    assert sess.find_data_file(state, moved / path.name) == (moved / "m.csv").resolve()


def test_missing_data_file(csv_session):
    c, path, data = csv_session
    data.unlink()
    state = sess.read_session(path)
    assert sess.find_data_file(state, path) is None
    assert [p.name for p in sess.data_candidates(state, path)] == ["m.csv", "m.csv"]


def test_changed_file_restores_what_fits(csv_session, tmp_path):
    c, path, data = csv_session
    x = np.linspace(0, 10, 20)
    pd.DataFrame({"x (s)": x, "a (V)": 3 * x}).to_csv(data, index=False)  # b is gone
    state = sess.read_session(path)
    d = new_ctl(tmp_path)
    warnings = sess.apply_session(d, state, data).warnings
    text = " | ".join(warnings)
    assert "'sum' could not be made again" in text  # it used B = b (V)
    assert "Not in the file any more" in text and "b (V)" in text
    assert "not in the file any more" in text  # the alias B
    assert d.spec.x == "x (s)" and d.spec.ys == ("a (V)",) and d.spec.yerr is None
    assert d.formula.columns_made == []
    assert "B" in d.formula.parameter_names()  # without its column, B is a parameter


def test_fit_rows_beyond_a_shorter_file_are_cut(csv_session, tmp_path):
    c, path, data = csv_session
    c.fit.set_range_by("rows")
    c.fit.set_row_range(2, 30)
    sess.save_session(c, path)
    pd.read_csv(data).head(10).to_csv(data, index=False)
    d = new_ctl(tmp_path)
    warnings = sess.apply_session(d, sess.read_session(path), data).warnings
    assert any("cut to 10" in w for w in warnings) and d.fit.row_range == (2, 10)


def test_import_settings_that_no_longer_fit(tmp_path):
    data = tmp_path / "t.txt"
    data.write_text("a b\n1 2\n3 4\n5 6\n")
    c = new_ctl(tmp_path)
    c.open(data)
    c.apply_options(c.options.with_changes(skip_rows=2))
    path = sess.save_session(c, tmp_path / "t")
    data.write_text("a b\n1 2\n")  # now too short for skip_rows=2 + header
    d = new_ctl(tmp_path)
    warnings = sess.apply_session(d, sess.read_session(path), data).warnings
    assert any("do not fit the file any more" in w for w in warnings)
    assert d.loaded is not None


# ---------------------------------------------------------------- bad session files


def _write(tmp_path, content) -> str:
    p = tmp_path / "x.plotlab.json"
    p.write_text(content if isinstance(content, str) else json.dumps(content))
    return p


def test_newer_version(csv_session, tmp_path):
    _, path, _ = csv_session
    state = json.loads(path.read_text())
    state["version"] = 2
    with pytest.raises(sess.SessionError, match="newer PlotLab .session version 2."):
        sess.read_session(_write(tmp_path, state))


@pytest.mark.parametrize(
    "content, message",
    [
        ('{"app": "PlotLab", "version": 1,', "broken JSON at line 1"),
        ("", "broken JSON"),
        ("[1, 2]", "not a PlotLab session"),
        ({"version": 1}, "not a PlotLab session"),
        ({"app": "PlotLab"}, "not a PlotLab session"),
        ({"app": "PlotLab", "version": "1"}, "is not a number"),
        ({"app": "PlotLab", "version": 0}, "unknown session version"),
        ({"app": "PlotLab", "version": 1, "plot": {}}, "incomplete"),
    ],
)
def test_bad_session_files(tmp_path, content, message):
    with pytest.raises(sess.SessionError, match=message):
        sess.read_session(_write(tmp_path, content))


def test_missing_session_file(tmp_path):
    with pytest.raises(sess.SessionError, match="does not exist"):
        sess.read_session(tmp_path / "nope.plotlab.json")


def test_suffix_added_and_no_nan_in_json(csv_session, tmp_path):
    c, _, _ = csv_session
    c.fit.set_bounds("k", 0, None)  # +inf bound must become null
    p = sess.save_session(c, tmp_path / "plain.json")
    assert p.name == "plain.plotlab.json"
    saved = json.loads(p.read_text())
    assert saved["fit"]["bounds"]["k"] == [0.0, None]


def test_fingerprint_changes_with_state(csv_session):
    c, _, _ = csv_session
    before = sess.fingerprint(c)
    c.update_spec(title="new")
    assert sess.fingerprint(c) != before
