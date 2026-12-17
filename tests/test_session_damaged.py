"""Damaged session files: only SessionError (or warnings), never a crash or a hang."""

import matplotlib

matplotlib.use("Agg")

import copy  # noqa: E402
import json  # noqa: E402
import time  # noqa: E402

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402

from plotlab import session as sess  # noqa: E402
from plotlab.gui.controller import PlotController  # noqa: E402
from plotlab.loaders import PresetStore  # noqa: E402

CODE = "__import__('os').system('echo hacked')"
BAD_VALUES = [None, -1, 10**400, [1, 2], {"a": 1}, "x" * 100_000, CODE]
SECONDS = 2.0


def _base_session(tmp_path_factory):
    """A version 2 session with two datasets (all new fields set), its data files."""
    folder = tmp_path_factory.mktemp("damaged")
    data = folder / "m.csv"
    x = np.linspace(0, 10, 40)
    pd.DataFrame({"x (s)": x, "a (V)": 2 * x + 1, "b (V)": np.sin(x)}).to_csv(data, index=False)
    data2 = folder / "n.csv"
    pd.DataFrame({"t (s)": x, "u (V)": x**2}).to_csv(data2, index=False)
    c = PlotController(PresetStore(folder / "presets.json"))
    c.open(data2)
    c.formula.set_formula(r"y = q x^2")
    c.formula.show_curve = True
    assert c.fit.run().ok
    c.add_file(data)
    c.set_display(0, name="second", color="#123456", linestyle="--", marker="s", y_axis="right")
    c.set_display(1, visible=True)
    c.update_spec(legend_loc="upper left")
    c.apply_options(c.options.with_changes(column_names=("x (s)", "a (V)", "b (V)")))
    c.update_spec(x="x (s)", ys=["a (V)", "b (V)"], yerr="b (V)", title="t", xlim=(1.0, 9.0))
    c.formula.set_alias("b (V)", "B")
    c.formula.set_formula(r"k x + B")
    c.formula.set_param("k", 2.5, lo=-5, hi=5)
    c.formula.add_column("sum", "V")
    c.formula.set_formula(r"y = k x + d")
    c.formula.show_curve = True
    c.fit.set_bounds("k", 0, 10)
    c.fit.set_fitted("d", True)
    c.fit.set_range(1, 9)
    c.fit.set_row_range(2, 30)
    assert c.fit.run().ok
    path = sess.save_session(c, folder / "base")
    return json.loads(path.read_text()), [data2, data], folder


def to_v1(state: dict) -> dict:
    """The active dataset of a version 2 session written as version 1 (Phase 4a)."""
    ds = state["datasets"][state["active"]]
    return {
        "app": "PlotLab",
        "version": 1,
        "data": ds["data"],
        "import": ds["import"],
        "plot": {**state["plot"], **ds["mapping"]},
        "formula": ds["formula"],
        "fit": ds["fit"],
    }


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    return _base_session(tmp_path_factory)


def _paths(value, prefix=()):
    """Every place in the JSON tree (objects, lists and leaves)."""
    yield prefix
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _paths(v, (*prefix, k))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _paths(v, (*prefix, i))


def _replace(state, where, value):
    state = copy.deepcopy(state)
    if not where:
        return value
    target = state
    for k in where[:-1]:
        target = target[k]
    target[where[-1]] = value
    return state


def _load(state, data, folder):
    """read + apply as the window does; returns warnings or the SessionError."""
    p = folder / "case.plotlab.json"
    p.write_text(json.dumps(state))
    try:
        checked = sess.read_session(p)
        ctl = PlotController(PresetStore(folder / "presets.json"))
        if checked["version"] == 2 and len(checked["datasets"]) > 1:
            data = [data[i % len(data)] for i in range(len(checked["datasets"]))]
        elif isinstance(data, list):
            data = data[1]  # the version 1 file is the active dataset (m.csv)
        return sess.apply_session(ctl, checked, data).warnings
    except sess.SessionError as e:
        return e


def _all_paths():
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:

        class _Factory:  # stand-in for tmp_path_factory at collection time
            n = 0

            def mktemp(self, name):
                self.n += 1
                path = Path(tmp) / f"{name}{self.n}"
                path.mkdir()
                return path

        state, _, _ = _base_session(_Factory())
    v2 = [f"v2:{'/'.join(map(str, p))}" for p in _paths(state)]
    v1 = [f"v1:{'/'.join(map(str, p))}" for p in _paths(to_v1(state))]
    return v2 + v1


@pytest.mark.parametrize("where", _all_paths())
def test_every_place_with_bad_values(base, where):
    """Version 2 (two datasets, all fields) and version 1 files, each value replaced."""
    state, data, folder = base
    version, where = where.split(":", 1)
    if version == "v1":
        state = to_v1(state)
    keys = tuple(int(k) if k.isdigit() else k for k in where.split("/") if k)
    for bad in BAD_VALUES:
        start = time.perf_counter()
        result = _load(_replace(state, keys, bad), data, folder)  # nothing but SessionError
        took = time.perf_counter() - start
        assert took < SECONDS, f"{where} = {str(bad)[:30]!r} took {took:.1f} s"
        if isinstance(result, sess.SessionError):
            assert len(str(result)) < 1000  # a readable message, not the bad value


@pytest.mark.parametrize(
    "where, value, message",
    [
        ("datasets/1/data/path", 5, "/datasets/1/data/path: expected text"),
        ("datasets/1/display/color", "red", "/datasets/1/display/color: not in the expected"),
        ("datasets/0/display/y_axis", "top", "/datasets/0/display/y_axis: expected one of"),
        ("datasets/0/display/visible", 1, "/datasets/0/display/visible: expected true"),
        ("datasets/0/display/name", "n" * 300, "/datasets/0/display/name: text longer"),
        ("datasets/0/display/marker", "*", "/datasets/0/display/marker: expected one"),
        ("active", 5, "/active: there are only 2 datasets"),
        ("active", -1, "/active: expected a whole number from 0 to 19"),
        ("datasets", [], "has no data file"),
        ("plot/legend_loc", "somewhere", "/plot/legend_loc: expected one of"),
        ("plot/xlog", "yes", "/plot/xlog: expected true or false"),
        ("datasets/1/mapping/ys", ["y"] * 20_000, "/datasets/1/mapping/ys: list longer than"),
    ],
)
def test_damage_is_named_by_its_json_path(base, where, value, message):
    state, data, folder = base
    keys = tuple(int(k) if k.isdigit() else k for k in where.split("/"))
    result = _load(_replace(state, keys, value), data, folder)
    assert isinstance(result, sess.SessionError)
    assert message in str(result) and "Nothing was changed" in str(result)


def test_more_than_20_datasets(base):
    state, data, folder = base
    many = _replace(state, ("datasets",), state["datasets"] * 11)
    result = _load(many, data, folder)
    assert isinstance(result, sess.SessionError)
    assert "/datasets: list longer than 20 items" in str(result)


@pytest.mark.parametrize(
    "where, value, message",
    [
        ("data/path", 5, "/data/path: expected text"),
        ("data/relative", ["a"], "/data/relative: expected text"),
        ("formula/parameters/0/value", 10**400, "/formula/parameters/0/value: number too large"),
        ("formula/parameters/0/min", 1e301, "/formula/parameters/0/min: number too large"),
        ("formula/curve/grid_points", "many", "/formula/curve/grid_points: expected a whole"),
        ("formula/curve/grid_points", 10**6, "from 2 to 100000"),
        ("fit/x_range/0", "abc", "/fit/x_range/0: expected a number"),
        ("fit/x_range/1", {"datetime": "nonsense"}, "/fit/x_range/1/datetime: not a date"),
        ("fit/result", [1, 2], "/fit/result: expected an object"),
        ("formula/columns/0/name", "c" * 100_000, "/formula/columns/0/name: text longer than 200"),
        ("formula/columns/0/name", 7, "/formula/columns/0/name: expected text"),
        ("plot/ys", ["y"] * 20_000, "/plot/ys: list longer than 10000"),
        ("plot/xlog", "yes", "/plot/xlog: expected true or false"),
        ("formula/mode", "python", "/formula/mode: expected one of"),
    ],
)
def test_version_1_damage_is_named_by_its_json_path(base, where, value, message):
    state, data, folder = base
    keys = tuple(int(k) if k.isdigit() else k for k in where.split("/"))
    result = _load(_replace(to_v1(state), keys, value), data, folder)
    assert isinstance(result, sess.SessionError)
    assert message in str(result) and "Nothing was changed" in str(result)


def test_nan_and_infinity_literals_are_refused(base):
    state, data, folder = base
    p = folder / "nan.plotlab.json"
    text = json.dumps(state).replace('"value": 2.5', '"value": NaN')
    p.write_text(text)
    with pytest.raises(sess.SessionError, match="not finite"):
        sess.read_session(p)


def test_deep_nesting_and_huge_files(base, tmp_path):
    p = tmp_path / "deep.plotlab.json"
    p.write_text("[" * 100_000 + "]" * 100_000)
    with pytest.raises(sess.SessionError):
        sess.read_session(p)
    big = tmp_path / "big.plotlab.json"
    big.write_bytes(b" " * (sess.MAX_FILE_BYTES + 1))
    with pytest.raises(sess.SessionError, match="too large"):
        sess.read_session(big)


def test_a_damaged_part_becomes_a_warning(base, monkeypatch):
    """A part that fails while it is applied is left at its defaults; the rest is restored."""
    state, data, folder = base
    from plotlab.gui.fit_controller import FitController

    def broken(self):
        raise RuntimeError("boom")

    monkeypatch.setattr(FitController, "run", broken)
    ctl = PlotController(PresetStore(folder / "presets.json"))
    warnings = sess.apply_session(ctl, sess.validate(state), data).warnings
    assert "m.csv: The fit could not be restored (RuntimeError: boom); defaults are used." in (
        warnings
    )
    assert ctl.active.path.name == "m.csv"
    assert ctl.fit.bounds == {} and ctl.fit.x_range == (None, None)  # defaults
    assert ctl.spec.title == "t" and ctl.formula.text == "y = k x + d"  # the rest is there
    assert [c.name for c in ctl.formula.columns_made] == ["sum"]
    assert ctl.datasets[0].color == "#123456"  # the other dataset is complete


def test_saved_import_options_that_break_the_loader(base):
    state, data, folder = base
    damaged = _replace(state, ("datasets", 1, "import", "options", "encoding"), "no-such-codec")
    warnings = _load(damaged, data, folder)
    assert isinstance(warnings, list)
    assert any("import settings" in w for w in warnings)
