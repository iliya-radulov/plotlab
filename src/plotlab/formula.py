"""Formulas: parse LaTeX (or a whitelisted plain-text syntax) and evaluate on columns.

No user text is ever passed to ``eval`` or ``exec``:

* LaTeX goes through SymPy's ``parse_latex`` (an ANTLR grammar that builds SymPy
  objects). Commands outside :data:`LATEX_COMMANDS` are refused first.
* Plain text is tokenised and checked against a strict whitelist (names, numbers,
  ``+ - * / ^ ** ( ) ,`` and one ``=``) before SymPy's ``parse_expr`` sees it, with
  empty builtins and a namespace that holds only SymPy number/symbol classes and the
  known functions.
* The parsed expression is checked node by node (only arithmetic, powers, numbers,
  symbols and the known functions are allowed). Before ``lambdify`` every symbol is
  renamed to a generated name (``_v0``, ``_v1``, ...), so the code that ``lambdify``
  generates contains no user-written names at all.

Names: column names such as ``Magnetic Field (Oe)`` cannot be written in a formula, so
each column gets an alias (``x``, ``y``, ``M_om``, ...). Every other free symbol that is
not a known constant (``pi``, ``e``) is a parameter.
"""

from __future__ import annotations

import io
import keyword
import math
import re
import tokenize
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
import sympy as sp

# ---------------------------------------------------------------- errors


class FormulaError(ValueError):
    """A formula that cannot be used. The message is meant for the user."""


# ---------------------------------------------------------------- date/time helpers


def _as_datetime(values, name: str) -> pd.DatetimeIndex:
    arr = np.asarray(values)
    if not np.issubdtype(arr.dtype, np.datetime64):
        raise FormulaError(f"{name}() needs a date/time column, for example {name}(t).")
    return pd.DatetimeIndex(arr.ravel())


def _hour(values):
    return _as_datetime(values, "hour").hour.to_numpy(dtype=float)


def _weekday(values):
    return _as_datetime(values, "weekday").day_of_week.to_numpy(dtype=float)


def _dayofyear(values):
    return _as_datetime(values, "dayofyear").day_of_year.to_numpy(dtype=float)


def _date(values):
    return _as_datetime(values, "date").normalize().to_numpy(dtype="datetime64[ns]")


# name -> (numpy implementation, description). Times are in UTC for zoned columns.
DATETIME_HELPERS = {
    "hour": (_hour, "hour of the day, 0-23"),
    "weekday": (_weekday, "day of the week, 0 = Monday ... 6 = Sunday"),
    "dayofyear": (_dayofyear, "day of the year, 1-366"),
    "date": (_date, "the date (midnight) of a date/time"),
}
_HELPER_FUNCS = {name: sp.Function(name) for name in DATETIME_HELPERS}

# Plain-text function names -> SymPy functions.
FUNCTIONS: dict[str, object] = {
    "sin": sp.sin,
    "cos": sp.cos,
    "tan": sp.tan,
    "asin": sp.asin,
    "acos": sp.acos,
    "atan": sp.atan,
    "arcsin": sp.asin,
    "arccos": sp.acos,
    "arctan": sp.atan,
    "sinh": sp.sinh,
    "cosh": sp.cosh,
    "tanh": sp.tanh,
    "exp": sp.exp,
    "log": sp.log,  # natural logarithm, as in SymPy and LaTeX \log
    "ln": sp.log,
    "log10": lambda a: sp.log(a, 10),
    "sqrt": sp.sqrt,
    "abs": sp.Abs,
    **_HELPER_FUNCS,
}
# SymPy function classes allowed in a parsed expression.
_ALLOWED_FUNCS = (
    sp.sin,
    sp.cos,
    sp.tan,
    sp.asin,
    sp.acos,
    sp.atan,
    sp.sinh,
    sp.cosh,
    sp.tanh,
    sp.exp,
    sp.log,
    sp.Abs,
)
CONSTANTS = {"pi": sp.pi, "e": sp.E}

# LaTeX commands accepted in the input (anything else is refused with a message).
GREEK = (
    "alpha beta gamma delta epsilon varepsilon zeta eta theta vartheta iota kappa lambda mu nu "
    "xi rho sigma tau upsilon phi varphi chi psi omega Gamma Delta Theta Lambda Xi Sigma "
    "Upsilon Phi Psi Omega"
).split()
LATEX_COMMANDS = set(GREEK) | {
    "frac",
    "dfrac",
    "tfrac",
    "sqrt",
    "sin",
    "cos",
    "tan",
    "arcsin",
    "arccos",
    "arctan",
    "sinh",
    "cosh",
    "tanh",
    "exp",
    "ln",
    "log",
    "cdot",
    "times",
    "left",
    "right",
    "pi",
    "operatorname",
    "mathrm",
    "text",
    ",",
    ";",
    "!",
    "quad",
}

_LATEX_CMD = re.compile(r"\\([A-Za-z]+|[,;!])")
_HELPER_LATEX = re.compile(r"\\(?:operatorname|mathrm|text)\{\s*([A-Za-z]+)\s*\}")
_SUBSCRIPT = re.compile(r"_\{((?:[^{}]|\{[^{}]*\})*)\}")  # one level of {} inside
_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


def is_valid_name(name: str) -> bool:
    """A name usable as an alias or parameter: letters, digits, ``_``, no ``__``."""
    return bool(
        _NAME.match(name)
        and "__" not in name
        and not name.endswith("_")
        and not keyword.iskeyword(name)
        and name not in FUNCTIONS
        and name not in CONSTANTS
    )


def latex_name(name: str) -> str:
    """How to write an alias or parameter in LaTeX: ``M_om`` -> ``M_{om}``."""
    base, _, sub = name.partition("_")
    if base in GREEK:
        base = "\\" + base
    return f"{base}_{{{sub}}}" if sub else base


# ---------------------------------------------------------------- parsed formula


@dataclass
class Formula:
    text: str
    mode: str  # "latex" or "text"
    expr: sp.Expr
    target: str | None = None  # left-hand side name, e.g. "y" in "y = ..."
    names: tuple[str, ...] = ()  # free symbol names, sorted

    def latex(self) -> str:
        """The parsed formula as LaTeX (for the preview)."""
        body = sp.latex(self.expr)
        return f"{latex_name(self.target)} = {body}" if self.target else body

    def parameters(self, aliases) -> list[str]:
        """Names that are neither aliases nor constants, in order of appearance."""
        aliases = set(aliases)
        return [n for n in self.names if n not in aliases]


def parse(text: str, mode: str = "latex", names=()) -> Formula:
    """Parse ``text`` (``mode`` "latex" or "text"). Raises FormulaError.

    ``names`` are known aliases. In LaTeX ``T_em`` means T_e times m; a known alias
    such as ``T_em`` is read as ``T_{em}`` instead, as it is shown in the alias table.
    """
    text = (text or "").strip()
    if not text:
        raise FormulaError("Type a formula.")
    if len(text) > MAX_LENGTH:
        raise FormulaError(
            f"The formula is too long ({len(text)} characters; at most {MAX_LENGTH})."
        )
    if mode not in ("latex", "text"):
        raise FormulaError(f"Unknown formula mode {mode!r}.")
    try:
        if mode == "latex":
            target, expr = _parse_latex(*_mark_known_names(text, names))
        else:
            target, expr = _parse_text(text)
        expr = _check_tree(expr)
    except RecursionError:  # e.g. hundreds of terms in a row
        raise FormulaError(
            "The formula is too deeply nested (too many terms or brackets in a row)."
        ) from None
    names = []
    for s in sorted(expr.free_symbols, key=lambda s: _first_index(text, s.name)):
        if not is_valid_name(s.name):
            raise FormulaError(f"{s.name!r} cannot be used as a name.")
        names.append(s.name)
    return Formula(text, mode, expr, target, tuple(names))


def _mark_known_names(text: str, names) -> tuple[str, dict[str, str]]:
    """Make known multi-letter names readable for parse_latex.

    ``T_em`` -> ``T_{em}``; a name without subscript such as ``Tc`` or ``other``
    becomes a placeholder ``N_{6000k}`` (returned in the dict) and is put back after
    parsing. Plain LaTeX would read both as products of single letters.
    """
    plain: dict[str, str] = {}
    for name in sorted(names, key=len, reverse=True):
        base, _, sub = name.partition("_")
        if not sub and len(name) > 1 and name not in GREEK:
            key = f"N_{60001 + len(plain)}"
            pattern = rf"(?<![A-Za-z_\\]){re.escape(name)}(?![A-Za-z0-9_])"
            new = re.sub(pattern, "N_{" + key[2:] + "}", text)
            if new != text:
                plain[key] = name
                text = new
            continue
        if len(sub) < 2:
            continue
        slash = r"\\" if base in GREEK else ""
        pattern = rf"(?<![A-Za-z_\\]){slash}{re.escape(base)}_{re.escape(sub)}(?![A-Za-z0-9_])"
        written = latex_name(name)
        text = re.sub(pattern, lambda _m, w=written: w, text)
    return text, plain


def _first_index(text: str, name: str) -> tuple[int, str]:
    """Where a name first appears, for listing parameters in the order they are typed."""
    base = name.split("_")[0]
    m = re.search(rf"(?<![A-Za-z]){re.escape(base)}(?![A-Za-z])", text)
    return (m.start() if m else len(text), name)


# ---------------------------------------------------------------- LaTeX


def _parse_latex(text: str, plain: dict[str, str] | None = None) -> tuple[str | None, sp.Expr]:
    from sympy.parsing.latex import LaTeXParsingError, parse_latex

    # 1. date/time helpers: \operatorname{hour}(t) -> placeholder function
    placeholders: dict[str, str] = {}

    def helper(m: re.Match) -> str:
        name = m.group(1)
        if name not in DATETIME_HELPERS:
            raise FormulaError(
                f"\\operatorname{{{name}}} / \\mathrm{{{name}}} is not supported: outside "
                f"subscripts only the date/time helpers ({', '.join(DATETIME_HELPERS)}) "
                "can be written this way."
            )
        key = f"Z_{{{90001 + len(placeholders)}}}"
        placeholders[key.replace("{", "").replace("}", "")] = name
        return key

    # \mathrm{c} etc. inside a subscript is only formatting: T_{\mathrm{c}} -> T_{c}
    text2 = _SUBSCRIPT.sub(
        lambda m: (
            "_{" + re.sub(r"\\(?:mathrm|text|operatorname)\{([^{}]*)\}", r"\1", m.group(1)) + "}"
        ),
        text,
    )
    text2 = _HELPER_LATEX.sub(helper, text2)

    # 2. only known commands
    for m in _LATEX_CMD.finditer(text2):
        cmd = m.group(1)
        if cmd not in LATEX_COMMANDS:
            raise FormulaError(f"The LaTeX command \\{cmd} is not supported.")
        if cmd in ("operatorname", "mathrm", "text"):
            # left over: \mathrm{c} inside a subscript is fine, anything else is not
            pass

    # 3. subscripts with several characters (T_{max}): SymPy would multiply the letters
    subs: dict[str, str] = {}

    def subscript(m: re.Match) -> str:
        inner = re.sub(r"\\(?:mathrm|text|operatorname)\{([^{}]*)\}", r"\1", m.group(1)).strip()
        if not re.fullmatch(r"[A-Za-z0-9]+", inner):
            raise FormulaError(f"Subscripts may only contain letters and digits: _{{{inner}}}.")
        if len(inner) == 1 or inner.isdigit():
            return "_{" + inner + "}"
        key = str(70001 + len(subs))
        subs[key] = inner
        return "_{" + key + "}"

    text2 = _SUBSCRIPT.sub(subscript, text2)
    if re.search(r"\\(?:mathrm|text|operatorname)", text2):
        raise FormulaError(
            "\\mathrm, \\text and \\operatorname are only supported in subscripts and for "
            f"the date/time helpers ({', '.join(DATETIME_HELPERS)})."
        )
    if text2.count("=") > 1:
        raise FormulaError("Use at most one '=' (for example y = A x + b).")
    for m in re.finditer(r"\d+(?:\.\d*)?", text):
        _check_digits(m.group(0))

    try:
        parsed = parse_latex(text2)  # builds the tree without evaluating it
    except LaTeXParsingError as e:
        raise FormulaError(f"Could not parse the LaTeX: {_first_line(e)}") from None
    except Exception as e:  # noqa: BLE001 - the ANTLR runtime raises various types
        raise FormulaError(f"Could not parse the LaTeX: {_first_line(e)}") from None

    def restore(name: str) -> str:
        name = name.replace("{", "").replace("}", "")
        if plain and name in plain:
            return plain[name]
        base, _, sub = name.partition("_")
        if sub in subs:
            sub = subs[sub]
        return f"{base}_{sub}" if sub else base

    def fix(e):
        """Placeholder functions -> helpers; A(x+1) -> A*(x+1); clean symbol names."""
        if isinstance(e, sp.Symbol):
            name = restore(e.name)
            if name in CONSTANTS:
                return CONSTANTS[name]
            return sp.Symbol(name)
        if isinstance(e, sp.core.function.AppliedUndef):
            fname = e.func.__name__.replace("{", "").replace("}", "")
            args = [fix(a) for a in e.args]
            if fname in placeholders:
                return _HELPER_FUNCS[placeholders[fname]](*args)
            if len(args) == 1:  # A(x+1) in LaTeX means A times (x+1)
                return fix(sp.Symbol(fname)) * args[0]
            raise FormulaError(f"Unknown function {restore(fname)!r}.")
        if isinstance(e, sp.Equality | sp.Rel):
            return type(e)(fix(e.lhs), fix(e.rhs), evaluate=False)
        if e.args:
            return e.func(*[fix(a) for a in e.args])
        return e

    if isinstance(parsed, bool | sp.logic.boolalg.BooleanAtom):
        raise FormulaError("Use at most one '=' (for example y = A x + b).")
    check_sizes(parsed)  # before fix(), which lets SymPy evaluate constant parts
    parsed = fix(parsed)
    return _split_target(parsed)


def _split_target(parsed) -> tuple[str | None, sp.Expr]:
    if isinstance(parsed, sp.Equality):
        if not isinstance(parsed.lhs, sp.Symbol) or not is_valid_name(parsed.lhs.name):
            raise FormulaError("The left side of '=' must be a single name, as in y = ...")
        return parsed.lhs.name, parsed.rhs
    if isinstance(parsed, sp.Rel):
        raise FormulaError("Comparisons (<, >) are not supported; use '=' or no '=' at all.")
    return None, parsed


def _first_line(e: Exception) -> str:
    return str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__


# ---------------------------------------------------------------- plain text

_ALLOWED_OPS = {"+", "-", "*", "/", "**", "^", "(", ")", ","}


def check_text(text: str) -> tuple[str | None, str]:
    """Whitelist check of a plain-text formula. Returns (target, right-hand side).

    Allowed: names (letters, digits, ``_``, no ``__``), numbers, ``+ - * / ^ **``,
    parentheses, commas inside function calls and one ``=`` after a single name.
    A name followed by ``(`` must be a known function.
    """
    if "__" in text:
        raise FormulaError("'__' is not allowed in a formula.")
    target = None
    if text.count("=") > 1 or "==" in text:
        raise FormulaError("Use at most one '=' (for example y = A*x + b).")
    if "=" in text:
        lhs, text = text.split("=", 1)
        text = text.strip()
        lhs = lhs.strip()
        if not is_valid_name(lhs):
            raise FormulaError("The left side of '=' must be a single name, as in y = ...")
        target = lhs
    text = text.strip()
    if "\n" in text or "\r" in text:
        raise FormulaError("A formula must be on one line.")
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (tokenize.TokenError, IndentationError, SyntaxError) as e:
        raise FormulaError(f"Could not read the formula: {e}") from None
    prev = None
    depth = 0
    for tok in tokens:
        kind, s = tok.type, tok.string
        if kind in (tokenize.NEWLINE, tokenize.NL, tokenize.ENDMARKER):
            continue
        if kind == tokenize.NAME:
            if keyword.iskeyword(s) or not _NAME.match(s):
                raise FormulaError(f"{s!r} is not allowed in a formula.")
        elif kind == tokenize.NUMBER:
            if re.search(r"[jJ]$", s) or s.lower().startswith(("0x", "0o", "0b")) or "_" in s:
                raise FormulaError(f"The number {s!r} is not allowed.")
            _check_number_token(s)
        elif kind == tokenize.OP:
            if s not in _ALLOWED_OPS:
                raise FormulaError(f"{s!r} is not allowed in a formula.")
            if s == "(":
                if prev is not None and prev.type == tokenize.NAME and prev.string not in FUNCTIONS:
                    raise FormulaError(
                        f"Unknown function {prev.string!r}. Known: "
                        f"{', '.join(sorted(FUNCTIONS))}. For a product write {prev.string}*(...)."
                    )
                depth += 1
            elif s == ")":
                depth -= 1
                if depth < 0:
                    raise FormulaError("A ')' has no matching '('.")
            elif s == "," and depth == 0:
                raise FormulaError("A ',' is only allowed between function arguments.")
        else:
            raise FormulaError(f"{s!r} is not allowed in a formula.")
        prev = tok
    if depth != 0:
        raise FormulaError("A '(' is not closed.")
    return target, text


def _parse_text(text: str) -> tuple[str | None, sp.Expr]:
    from sympy.parsing.sympy_parser import parse_expr, standard_transformations

    target, rhs = check_text(text)
    rhs = rhs.replace("^", "**")
    global_dict = {
        "__builtins__": {},
        "Symbol": sp.Symbol,
        "Integer": sp.Integer,
        "Float": sp.Float,
        "Rational": sp.Rational,
        # used by parse_expr(evaluate=False) for the operators
        "Add": sp.Add,
        "Mul": sp.Mul,
        "Pow": sp.Pow,
    }
    local_dict = dict(FUNCTIONS)
    local_dict.update(CONSTANTS)
    try:
        # first without evaluating anything, to check the sizes; then for real
        for evaluate in (False, True):
            expr = parse_expr(
                rhs,
                local_dict=local_dict,
                global_dict=global_dict,
                transformations=standard_transformations,
                evaluate=evaluate,
            )
            if not evaluate:
                check_sizes(expr)
    except FormulaError:
        raise
    except (SyntaxError, TypeError, ValueError, NameError, AttributeError) as e:
        raise FormulaError(f"Could not parse the formula: {_first_line(e)}") from None
    return target, expr


# ---------------------------------------------------------------- size limits
#
# SymPy works with exact integers, so 9**9**9**9 or 10**10**10 would be computed
# digit by digit and never finish, and 1e999999 hangs while it is read. These checks
# run on the text and on the unevaluated tree, before SymPy evaluates anything.

MAX_LENGTH = 2000  # characters
MAX_DIGITS = 15  # in a number literal
MAX_EXP10 = 300  # |exponent| of a literal such as 1e300
MAX_POWER = 1000  # |constant exponent| in a power
MAX_POW_NESTING = 2  # powers inside exponents: x^(a^(b^c)) is the most
MAX_CONSTANT_LOG10 = 1000  # a constant power may be at most about 1e1000
TOO_LARGE = "Number or exponent too large"


def _check_digits(digits: str) -> None:
    significant = digits.replace(".", "").lstrip("0")
    if len(significant) > MAX_DIGITS:
        raise FormulaError(f"{TOO_LARGE}: {digits[:20]}… has more than {MAX_DIGITS} digits.")


def _check_number_token(s: str) -> None:
    """A Python number literal such as 12, 1.5, .5, 1e-3, 6.02E23."""
    mantissa, _, exponent = s.lower().partition("e")
    _check_digits(mantissa)
    if exponent:
        try:
            e = int(exponent)
        except ValueError:
            raise FormulaError(f"The number {s!r} is not allowed.") from None
        if abs(e) > MAX_EXP10:
            raise FormulaError(f"{TOO_LARGE}: {s} (the exponent may be at most ±{MAX_EXP10}).")


def check_sizes(expr) -> None:
    """Refuse huge literals and powers in an unevaluated SymPy tree (FormulaError)."""
    _walk_sizes(expr, 0)


def _walk_sizes(e, depth: int) -> None:
    if isinstance(e, sp.Rational):  # Integer too
        if max(abs(e.p), abs(e.q)).bit_length() * LOG10_2 > MAX_DIGITS + 1:
            raise FormulaError(f"{TOO_LARGE}: a number has more than {MAX_DIGITS} digits.")
        return
    if isinstance(e, sp.Float):
        if abs(_float_log10(e)) > MAX_EXP10 + 1:
            raise FormulaError(f"{TOO_LARGE}: the exponent may be at most ±{MAX_EXP10}.")
        return
    if isinstance(e, sp.Pow):
        if depth > MAX_POW_NESTING:
            raise FormulaError(f"{TOO_LARGE}: too many powers inside exponents.")
        base, exponent = e.args
        _walk_sizes(base, depth)
        _walk_sizes(exponent, depth + 1)
        if not exponent.free_symbols and _log10_bound(exponent) > np.log10(MAX_POWER) + 1e-9:
            raise FormulaError(f"{TOO_LARGE}: an exponent is larger than {MAX_POWER}.")
        if not e.free_symbols and _log10_bound(e) > MAX_CONSTANT_LOG10 + 1e-9:
            raise FormulaError(f"{TOO_LARGE}: a power is larger than 10^{MAX_CONSTANT_LOG10}.")
        return
    for a in getattr(e, "args", ()):
        if isinstance(a, sp.Basic):
            _walk_sizes(a, depth)
    if isinstance(e, sp.Mul | sp.Add):  # e.g. 10^999 * 10^999 * x
        constant = [a for a in e.args if not a.free_symbols]
        if len(constant) > 1 and _log10_bound(e.func(*constant, evaluate=False)) > (
            MAX_CONSTANT_LOG10 + 1e-9
        ):
            raise FormulaError(f"{TOO_LARGE}: a constant is larger than 10^{MAX_CONSTANT_LOG10}.")


LOG10_2 = float(np.log10(2.0))


def _float_log10(f: sp.Float) -> float:
    sign, man, exp, bc = f._mpf_
    return 0.0 if not man else (exp + bc) * LOG10_2


def _log10_bound(e) -> float:
    """About log10 of |e| for a constant tree, without computing e (inf = too large)."""
    if isinstance(e, sp.Rational):
        return math.log10(abs(e.p)) - math.log10(e.q) if e.p else -np.inf
    if isinstance(e, sp.Float):
        return _float_log10(e)
    if isinstance(e, sp.NumberSymbol):
        return 0.5
    if isinstance(e, sp.Add):
        return max((_log10_bound(a) for a in e.args), default=0.0) + np.log10(len(e.args))
    if isinstance(e, sp.Mul):
        return sum(max(0.0, _log10_bound(a)) for a in e.args)
    if isinstance(e, sp.Pow):
        base, exponent = e.args
        if _log10_bound(exponent) > np.log10(MAX_POWER) + 1e-9:
            return np.inf
        try:
            power = abs(complex(exponent.evalf()))  # at most about MAX_POWER: safe
        except (TypeError, ValueError):
            return np.inf
        return power * max(0.0, _log10_bound(base))
    if isinstance(e, sp.exp):
        la = _log10_bound(e.args[0])
        return np.inf if la > 300 else 10.0**la * 0.4343
    if e.args:  # sin, log, sqrt, ... : not larger than their argument for our purpose
        return max(max(0.0, _log10_bound(a)) for a in e.args if isinstance(a, sp.Basic))
    return 0.0


# ---------------------------------------------------------------- tree check


def _check_tree(expr) -> sp.Expr:
    if isinstance(expr, bool | sp.logic.boolalg.BooleanAtom) or not isinstance(expr, sp.Expr):
        raise FormulaError("The formula is not an expression.")
    for node in sp.preorder_traversal(expr):
        if isinstance(node, sp.Symbol | sp.Number | sp.NumberSymbol):
            continue
        if node is sp.I or node is sp.zoo or node in (sp.oo, -sp.oo, sp.nan):
            if node is sp.I:
                raise FormulaError("The formula contains the imaginary unit; only real values.")
            raise FormulaError("The formula contains infinity or an undefined value.")
        if isinstance(node, sp.Add | sp.Mul | sp.Pow):
            continue
        if isinstance(node, _ALLOWED_FUNCS):
            continue
        if isinstance(node, sp.core.function.AppliedUndef) and node.func.__name__ in _HELPER_FUNCS:
            continue
        if isinstance(node, sp.Tuple):
            continue
        kind = type(node).__name__
        raise FormulaError(f"{kind} is not supported in a formula.")
    return expr


# ---------------------------------------------------------------- aliases

_UNIT_SUFFIX = re.compile(r"\s*[\(\[][^()\[\]]*[\)\]]\s*$")


def make_aliases(
    columns: list[str],
    x: str | None = None,
    y: str | None = None,
    keep: dict | None = None,
    reserved: dict[str, str] | None = None,
) -> dict[str, str]:
    """Short, unique formula names for columns: ``{alias: column}``.

    The plotted X and Y get ``x`` and ``y``. Others get the first letter of the name
    plus a subscript (``Moment (emu)`` -> ``M_om``, ``Magnetic Field (Oe)`` -> ``M_f``,
    ``col3`` -> ``c_3``); ``keep`` ({column: alias}) keeps aliases the user edited;
    ``reserved`` ({alias: name}) are fixed names such as ``row``, listed first.
    """
    out: dict[str, str] = dict(reserved or {})  # e.g. {"row": "(row number)"}
    taken: set[str] = set(out)
    keep = keep or {}
    for col in columns:
        a = keep.get(col)
        if a and is_valid_name(a) and a not in taken:
            out[a] = col
            taken.add(a)
    for col, a in ((x, "x"), (y, "y")):
        if col and col in columns and col not in out.values() and a not in taken:
            out[a] = col
            taken.add(a)
    for col in columns:
        if col in out.values():
            continue
        base = _suggest(col)
        a, k = base, 2
        while a in taken or not is_valid_name(a):
            a, k = f"{base}{k}", k + 1
        out[a] = col
        taken.add(a)
    return out


def _suggest(col: str) -> str:
    name = _UNIT_SUFFIX.sub("", col).strip() or col
    m = re.fullmatch(r"col(\d+)", name)
    if m:
        return f"c_{m.group(1)}"
    words = re.findall(r"[A-Za-z]+|\d+", name)
    if not words:
        return "c"
    first = words[0]
    if len(words) == 1:
        sub = first[1:3].lower()
    else:
        sub = "".join(w[0].lower() for w in words[1:3])
    return f"{first[0]}_{sub}" if sub else first[0]


def check_alias(alias: str, column: str, aliases: dict[str, str]) -> None:
    """Raise FormulaError if ``alias`` cannot be used for ``column``."""
    if not is_valid_name(alias):
        raise FormulaError(
            f"{alias!r} is not a valid name: use letters, digits and '_' (e.g. M_s), "
            "not a function name, pi or e."
        )
    if aliases.get(alias, column) != column:
        raise FormulaError(f"{alias!r} is already the alias of {aliases[alias]!r}.")


# ---------------------------------------------------------------- evaluation


@dataclass
class Evaluation:
    values: np.ndarray
    messages: list[str] = field(default_factory=list)


def compile_formula(formula: Formula):
    """A numpy function of the formula's names (in ``formula.names`` order)."""
    safe = [sp.Symbol(f"_v{i}") for i in range(len(formula.names))]
    expr = formula.expr.xreplace(
        {sp.Symbol(n): s for n, s in zip(formula.names, safe, strict=True)}
    )
    helpers = {name: impl for name, (impl, _) in DATETIME_HELPERS.items()}
    try:
        return sp.lambdify(safe, expr, modules=[helpers, "numpy"])
    except Exception as e:  # noqa: BLE001
        raise FormulaError(f"Could not prepare the formula: {_first_line(e)}") from None


def evaluate(
    formula: Formula,
    columns: dict[str, np.ndarray],
    params: dict[str, float],
    n: int | None = None,
) -> Evaluation:
    """Evaluate on arrays. ``columns``: alias -> values; ``params``: name -> number.

    Every name of the formula must be in one of the two. Division by zero gives NaN,
    and so do undefined values (log of a negative number); both are counted in the
    messages. Complex results are refused.
    """
    dates = {n for n in formula.names if n in columns and _is_dates(columns[n])}
    if dates:
        outside = _symbols_outside_helpers(formula.expr) & dates
        if outside:
            name = sorted(outside)[0]
            raise FormulaError(
                f"{name!r} is a date/time column. Use it inside "
                f"{', '.join(f'{h}({name})' for h in DATETIME_HELPERS)}, not directly."
            )
    args = []
    for name in formula.names:
        if name in columns:
            args.append(columns[name])
        elif name in params:
            args.append(float(params[name]))
        else:
            raise FormulaError(f"Unknown name {name!r}.")
    func = compile_formula(formula)
    with np.errstate(all="ignore"):
        try:
            out = func(*args)
        except FormulaError:
            raise
        except TypeError as e:
            raise FormulaError(
                "The formula mixes dates with numbers. Date/time columns can only be used "
                f"inside {', '.join(f'{h}()' for h in DATETIME_HELPERS)}. ({_first_line(e)})"
            ) from None
        except (ValueError, ZeroDivisionError, OverflowError, FloatingPointError) as e:
            raise FormulaError(f"Could not evaluate the formula: {_first_line(e)}") from None
    out = np.asarray(out)
    size = n if n is not None else _common_size(args)
    if out.ndim == 0:
        out = np.full(size, out[()])
    messages = []
    if np.iscomplexobj(out):
        bad = np.abs(out.imag) > 1e-12 * np.maximum(1.0, np.abs(out.real))
        if bad.any():
            raise FormulaError(
                f"{int(bad.sum())} value(s) are complex numbers (for example the square root "
                "of a negative number with a fractional power). Only real results are supported."
            )
        out = out.real
    if np.issubdtype(out.dtype, np.datetime64):
        return Evaluation(out.astype("datetime64[ns]"), messages)
    try:
        out = out.astype(float)
    except (TypeError, ValueError):
        raise FormulaError("The formula did not give numbers.") from None
    finite_in = _finite_inputs(args, len(out))
    inf = np.isinf(out)
    if inf.any():
        messages.append(
            f"{int(inf.sum())} value(s) are infinite (division by zero, log of 0 or overflow) "
            "and are shown as NaN."
        )
        out = np.where(inf, np.nan, out)
    undefined = np.isnan(out) & finite_in & ~inf
    if undefined.any():
        messages.append(
            f"{int(undefined.sum())} value(s) are undefined (for example log or square root of "
            "a negative number, or 0/0) and are NaN."
        )
    return Evaluation(out, messages)


def _is_dates(a) -> bool:
    return np.issubdtype(np.asarray(a).dtype, np.datetime64)


def _symbols_outside_helpers(expr) -> set[str]:
    helpers = {
        f: sp.Symbol(f"_helper{i}")
        for i, f in enumerate(expr.atoms(sp.Function))
        if f.func.__name__ in _HELPER_FUNCS
    }
    return {s.name for s in expr.xreplace(helpers).free_symbols}


def _common_size(args) -> int:
    sizes = [np.size(a) for a in args if np.ndim(a) > 0]
    return max(sizes) if sizes else 1


def _finite_inputs(args, n: int) -> np.ndarray:
    ok = np.ones(n, dtype=bool)
    for a in args:
        a = np.asarray(a)
        if a.ndim == 0 or a.shape[0] != n:
            continue
        if np.issubdtype(a.dtype, np.datetime64):
            ok &= ~np.isnat(a)
        elif np.issubdtype(a.dtype, np.number):
            ok &= np.isfinite(a)
    return ok


# ---------------------------------------------------------------- preview


def render_latex_png(latex: str, dpi: int = 110, color: str = "black") -> bytes | None:
    """PNG of ``latex`` drawn by matplotlib's mathtext (no TeX install). None if it fails."""
    from matplotlib import mathtext

    buf = io.BytesIO()
    try:
        mathtext.math_to_image(f"${latex}$", buf, dpi=dpi, format="png", color=color)
    except Exception:  # noqa: BLE001 - mathtext cannot draw everything SymPy prints
        return None
    return buf.getvalue()
