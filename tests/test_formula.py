"""plotlab.formula: parsing, aliases, evaluation, errors and safety (no Qt)."""

import builtins

import numpy as np
import pandas as pd
import pytest
import sympy as sp

from plotlab import formula as fm
from plotlab.formula import FormulaError, evaluate, make_aliases, parse

X = np.array([0.5, 1.0, 2.0, 4.0])


def ev(text, mode="latex", cols=None, **params):
    f = parse(text, mode)
    return evaluate(f, cols if cols is not None else {"x": X}, params)


# ---------------------------------------------------------------- LaTeX forms that work


@pytest.mark.parametrize(
    "latex, names, check",
    [
        (r"y = A \sin(\omega x) + c", ("A", "omega", "x", "c"), None),
        (r"\frac{\sqrt{M}}{H}", ("M", "H"), None),
        (r"\exp(-x/\tau)", ("x", "tau"), None),
        (r"T_c x", ("T_c", "x"), None),
        (r"T_{max} + T_{\mathrm{c}}", ("T_c", "T_max"), None),
        (r"\ln(x)", ("x",), lambda f: f.expr == sp.log(sp.Symbol("x"))),
        (r"\log(x)", ("x",), lambda f: f.expr == sp.log(sp.Symbol("x"))),  # natural log
        (r"\log_{10}(x)", ("x",), None),
        (r"\sqrt[3]{x}", ("x",), None),
        (r"A x^{n}", ("A", "x", "n"), None),
        (r"A(x+1)", ("A", "x"), lambda f: f.expr == sp.Symbol("A") * (sp.Symbol("x") + 1)),
        (r"e^{-x} \pi", ("x",), lambda f: f.expr == sp.pi * sp.exp(-sp.Symbol("x"))),
        (r"|x| \cdot 2", ("x",), None),
        (r"2 \times 10^{3} x", ("x",), None),
        (r"\frac{1}{1+e^{-x}}", ("x",), None),
        (r"\sin^2(x) + \cosh(x)", ("x",), None),
        (r"\theta_{D} + \alpha_1", ("theta_D", "alpha_1"), None),
        (r"M_{om}", ("M_om",), None),
        (r"\operatorname{hour}(t)", ("t",), None),
        (r"\mathrm{weekday}(t) + \text{dayofyear}(t)", ("t",), None),
    ],
)
def test_latex_forms(latex, names, check):
    f = parse(latex)
    assert set(f.names) == set(names)
    if check:
        assert check(f)
    assert fm.render_latex_png(f.latex()) is not None  # the preview can be drawn


def test_target_and_parameters():
    f = parse(r"y = A \sin(\omega x) + c")
    assert f.target == "y"
    assert f.parameters({"x": "col", "y": "col2"}) == ["A", "omega", "c"]


@pytest.mark.parametrize(
    "latex, message",
    [
        (r"\sum_{i=1}^{3} i", r"\sum is not supported"),
        (r"\int x dx", r"\int is not supported"),
        (r"\frac{d}{dx} x", "Derivative is not supported"),
        (r"\mathrm{d}x", "is not supported"),
        (r"\operatorname{foo}(x)", "is not supported"),
        (r"\sqrt{x", "Could not parse"),
        (r"\sqrt{-1}", "imaginary unit"),
        (r"y = x = 2", "at most one '='"),
        (r"x + y = 2", "single name"),
        (r"x < 2", "Comparisons"),
        (r"x!", "factorial is not supported"),
        (r"\infty x", r"\infty is not supported"),
        ("", "Type a formula"),
    ],
)
def test_latex_errors(latex, message):
    with pytest.raises(FormulaError, match=message.replace("\\", "\\\\")):
        parse(latex)


# ---------------------------------------------------------------- plain text


def test_text_mode():
    f = parse("y = A*sin(omega*x) + c", "text")
    assert f.target == "y" and set(f.names) == {"A", "omega", "x", "c"}
    assert ev("x^2 + 1.5e3", "text").values.tolist() == (X**2 + 1500).tolist()
    assert ev("log10(x) + ln(1) + abs(-x)", "text").values == pytest.approx(np.log10(X) + X)
    assert ev(
        "hour(t)",
        "text",
        cols={"t": pd.date_range("2024-1-1 03:00", periods=2, freq="h").to_numpy()},
    ).values.tolist() == [3.0, 4.0]


@pytest.mark.parametrize(
    "text, message",
    [
        ('__import__("os").system("echo hi")', "'__' is not allowed"),
        ('open("/etc/passwd")', "Unknown function 'open'"),
        ("eval(x)", "Unknown function 'eval'"),
        ("exec(x)", "Unknown function 'exec'"),
        ("x.real", r"'\.' is not allowed"),
        ("().__class__", "'__' is not allowed"),
        ("[x for x in y]", r"'\[' is not allowed"),
        ("lambda: 1", "'lambda' is not allowed"),
        ("x if x else 1", "'if' is not allowed"),
        ('"text"', "not allowed"),
        ("x; y", "';' is not allowed"),
        ("x == 1", "at most one '='"),
        ("A(x+1)", "Unknown function 'A'"),
        ("sin(x", "not closed|Could not read"),
        ("x)", "no matching"),
        ("1j * x", "not allowed"),
        ("x\ny", "one line"),
        ("{x}", r"'\{' is not allowed"),
        ("x @ y", "'@' is not allowed"),
        ("sin(x, y", "not closed|Could not read"),
        ("pi = 3", "single name"),
    ],
)
def test_text_whitelist_rejects(text, message):
    with pytest.raises(FormulaError, match=message):
        parse(text, "text")


def test_no_code_execution_path(monkeypatch):
    """Dangerous input is refused before SymPy sees it; nothing is opened or imported."""
    calls = []
    real_import = builtins.__import__

    def spy_open(*a, **k):
        calls.append(("open", a))
        raise AssertionError("open() was called")

    def spy_import(name, *a, **k):
        if name in ("os", "subprocess", "shutil"):
            calls.append(("import", name))
            raise AssertionError(f"import {name}")
        return real_import(name, *a, **k)

    import sympy.parsing.sympy_parser as sparser

    parse_calls = []
    real_parse = sparser.parse_expr
    monkeypatch.setattr(
        sparser, "parse_expr", lambda *a, **k: parse_calls.append(a) or real_parse(*a, **k)
    )
    monkeypatch.setattr(builtins, "open", spy_open)
    monkeypatch.setattr(builtins, "__import__", spy_import)
    attacks = [
        '__import__("os").system("touch /tmp/x")',
        'open("/etc/passwd").read()',
        "getattr(x, 'y')",
        "globals()",
        "x.__class__.__bases__",
        "(lambda: 0)()",
        "breakpoint()",
        "compile('1', 'f', 'eval')",
    ]
    for text in attacks:
        with pytest.raises(FormulaError):
            parse(text, "text")
    for latex in [r"\input{/etc/passwd}", r"\operatorname{__import__}(x)", r"\write18{ls}"]:
        with pytest.raises(FormulaError):
            parse(latex, "latex")
    monkeypatch.setattr(builtins, "open", real_open := builtins.open)  # noqa: F841
    assert calls == []
    assert parse_calls == []  # every attack was stopped by the whitelist itself


def test_lambdify_never_sees_user_names():
    f = parse(r"A x + c")
    func = fm.compile_formula(f)
    import inspect

    src = inspect.getsource(func)
    assert "_v0" in src and "A" not in src.split(":", 1)[1].replace("_v", "")


# ---------------------------------------------------------------- evaluation


def test_evaluate_with_parameters():
    r = ev(r"y = A \sin(\omega x) + c", A=2, omega=0.5, c=1)
    assert r.values == pytest.approx(2 * np.sin(0.5 * X) + 1)
    assert r.messages == []


def test_division_by_zero_is_nan_with_count():
    r = ev(r"\frac{1}{x - 1}")
    assert np.isnan(r.values[1]) and np.isfinite(r.values[[0, 2, 3]]).all()
    assert "1 value(s) are infinite" in r.messages[0]


def test_undefined_values_are_counted():
    r = ev(r"\ln(x - 1.5)")
    assert np.isnan(r.values[:2]).all()
    assert any("2 value(s) are undefined" in m for m in r.messages)


def test_nan_inputs_are_not_counted_as_errors():
    r = evaluate(parse("2x"), {"x": np.array([1.0, np.nan])}, {})
    assert r.messages == []


def test_constant_formula_fills_rows():
    assert evaluate(parse("A + 1"), {}, {"A": 2}, n=3).values.tolist() == [3, 3, 3]


def test_unknown_name_is_reported():
    with pytest.raises(FormulaError, match="Unknown name 'B'"):
        evaluate(parse("B x"), {"x": X}, {})


def test_complex_results_are_refused():
    # SymPy keeps (-8)^(1/3) as a complex root; the result is refused, not truncated
    with pytest.raises(FormulaError, match="complex numbers"):
        ev(r"(-8)^{1/3} x")
    # a negative base with a fractional power of the data gives NaN (counted) instead
    r = ev(r"(-x)^{0.5}")
    assert np.isnan(r.values).all() and "4 value(s) are undefined" in r.messages[0]


# ---------------------------------------------------------------- date/time helpers


@pytest.fixture
def times():
    return pd.to_datetime(["2024-01-01 05:30", "2024-03-01 23:10", "2024-12-31 00:00"]).to_numpy()


def test_datetime_helpers(times):
    cols = {"t": times}
    assert ev(r"\operatorname{hour}(t)", cols=cols).values.tolist() == [5, 23, 0]
    assert ev("weekday(t)", "text", cols=cols).values.tolist() == [0, 4, 1]  # Mon, Fri, Tue
    assert ev("dayofyear(t)", "text", cols=cols).values.tolist() == [1, 61, 366]
    d = ev("date(t)", "text", cols=cols).values
    assert d.dtype == "datetime64[ns]" and str(d[1])[:10] == "2024-03-01"


def test_dates_cannot_be_used_directly(times):
    with pytest.raises(FormulaError, match="date/time column"):
        ev("t + 1", "text", cols={"t": times})


def test_helpers_need_dates():
    with pytest.raises(FormulaError, match="hour\\(\\) needs a date/time column"):
        ev("hour(x)", "text")


# ---------------------------------------------------------------- aliases


def test_make_aliases():
    cols = [
        "Temperature (K)",
        "Magnetic Field (Oe)",
        "Moment (emu)",
        "M. Std. Err. (emu)",
        "col3",
        "AV Force",
        "AV Force_2",
        "#Count",
    ]
    a = make_aliases(cols, x="Magnetic Field (Oe)", y="Moment (emu)")
    assert a["x"] == "Magnetic Field (Oe)" and a["y"] == "Moment (emu)"
    assert a["T_em"] == "Temperature (K)"
    assert a["c_3"] == "col3"
    assert a["A_f"] == "AV Force" and a["A_f2"] == "AV Force_2"
    assert sorted(a.values()) == sorted(cols)
    assert all(fm.is_valid_name(k) for k in a)
    for k in a:  # every alias can be written in LaTeX and is read back as itself
        assert parse(fm.latex_name(k)).names == (k,)


def test_alias_edits_are_kept_and_checked():
    cols = ["Temperature (K)", "Moment (emu)"]
    a = make_aliases(cols, keep={"Moment (emu)": "M"})
    assert a["M"] == "Moment (emu)"
    with pytest.raises(FormulaError, match="already the alias"):
        fm.check_alias("M", "Temperature (K)", a)
    for bad in ("sin", "pi", "e", "2x", "a__b", "x y", "lambda", "T_"):
        with pytest.raises(FormulaError, match="not a valid name"):
            fm.check_alias(bad, "Temperature (K)", a)


def test_known_aliases_need_no_braces():
    # plain LaTeX: T_em is T_e times m; a known alias T_em is read as T_{em}
    assert set(parse("x + T_em").names) == {"x", "T_e", "m"}
    assert parse(r"x + 2T_em + \frac{T_em}{x}", names=["x", "T_em"]).names == ("x", "T_em")
    assert parse(r"\theta_DD", names=["theta_DD"]).latex() == r"\theta_{DD}"
    # names without subscript, too: Tc and other are not products of letters
    f = parse(r"other = \frac{Tc}{x} + \omega", names=["x", "Tc", "other"])
    assert f.target == "other" and f.names == ("Tc", "x", "omega")
    assert set(parse("Tc").names) == {"T", "c"}  # not a known name: plain LaTeX


# ---------------------------------------------------------------- limits against huge numbers

_TIMED = """
import sys, time
from plotlab.formula import FormulaError, parse
start = time.perf_counter()
try:
    parse(sys.argv[1], sys.argv[2])
    outcome = "parsed"
except FormulaError as e:
    outcome = "FormulaError: " + str(e)
print(f"{time.perf_counter() - start:.3f}")
print(outcome)
"""


@pytest.mark.parametrize(
    "text, mode",
    [
        ("9**9**9**9", "text"),
        ("10**10**10", "text"),
        ("1e999999", "text"),
        (r"9^{9^{9^{9}}}", "latex"),
        (r"10^{10^{10}}", "latex"),
    ],
)
def test_huge_numbers_fail_fast(text, mode):
    """Each must give FormulaError in under 1 s. The parse runs in a child process
    with a hard timeout, so a regression fails instead of hanging the test run."""
    import subprocess
    import sys

    try:
        done = subprocess.run(
            [sys.executable, "-c", _TIMED, text, mode],
            capture_output=True,
            text=True,
            timeout=30,  # includes starting Python and importing SymPy
        )
    except subprocess.TimeoutExpired:
        pytest.fail(f"parse({text!r}) did not finish within 30 s")
    assert done.returncode == 0, done.stderr
    seconds, outcome = done.stdout.strip().splitlines()
    assert outcome.startswith("FormulaError: Number or exponent too large"), outcome
    assert float(seconds) < 1.0


@pytest.mark.parametrize(
    "text, mode",
    [
        ("2**1001", "text"),
        ("x**(10**10)", "text"),
        ("x**(y**(z**(w**v)))", "text"),  # powers nested more than twice in exponents
        ("(9**1000)**1000", "text"),
        ("10**999 * 10**999 * x", "text"),
        ("1234567890123456", "text"),  # 16 digits
        ("0.0000012345678901234567", "text"),
        ("1e301", "text"),
        ("1e-301", "text"),
        (r"2^{1001} x", "latex"),
        (r"x^{y^{z^{w^{v}}}}", "latex"),
        (r"12345678901234567 x", "latex"),
        (r"\frac{1}{2}^{1001}", "latex"),
    ],
)
def test_size_limits(text, mode):
    with pytest.raises(FormulaError, match="Number or exponent too large"):
        parse(text, mode)


@pytest.mark.parametrize(
    "text, mode",
    [
        ("2**1000", "text"),
        ("x**(y**(z**w))", "text"),
        ("123456789012345 * x", "text"),  # 15 digits
        ("1e300 + 1e-300", "text"),
        ("6.02e23 * x", "text"),
        ("(1/2)**1000", "text"),
        (r"2^{1000} x", "latex"),
        (r"x^{-1000}", "latex"),
    ],
)
def test_limits_allow_ordinary_large_values(text, mode):
    parse(text, mode)


def test_length_limit():
    with pytest.raises(FormulaError, match="too long .2001 characters; at most 2000"):
        parse("x" + "+x" * 1000, "text")
    parse("x" * 1999, "text")  # a (silly) 1999-character name is fine
    with pytest.raises(FormulaError, match="too deeply nested"):  # not a RecursionError
        parse("x" + "+x" * 900, "text")
