"""Fit formula parameters to data with ``scipy.optimize.curve_fit`` (no Qt).

The formula comes from :mod:`plotlab.formula`; the data are arrays per alias. Any
subset of the parameters is fitted, the rest stay fixed at their values. A fit that
fails returns a :class:`FitResult` with ``ok=False`` and a message, never raises.
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import OptimizeWarning, curve_fit

from plotlab.formula import Formula, FormulaError, compile_formula

MAX_EVALUATIONS = 20_000


@dataclass
class FitResult:
    ok: bool
    message: str
    values: dict[str, float] = field(default_factory=dict)  # every parameter
    stderr: dict[str, float] = field(default_factory=dict)  # fitted ones (NaN if unknown)
    fitted: tuple[str, ...] = ()
    r_squared: float = float("nan")
    rmse: float = float("nan")
    n_points: int = 0
    mask: np.ndarray | None = None  # rows used
    y_fit: np.ndarray | None = None  # model on the rows used
    residuals: np.ndarray | None = None  # data - model on the rows used
    warnings: list[str] = field(default_factory=list)


def fit(
    formula: Formula,
    columns: dict[str, np.ndarray],
    y: np.ndarray,
    params: dict[str, float],
    fit_names: list[str],
    bounds: dict[str, tuple[float, float]] | None = None,
    mask: np.ndarray | None = None,
) -> FitResult:
    """Fit ``fit_names`` so that ``formula`` matches ``y``.

    ``columns``: alias -> values (same length as ``y``), ``params``: start values for
    all parameters, ``bounds``: name -> (min, max), use +-inf for none, ``mask``:
    rows to use (for example the X range). Rows with NaN in the data are left out.
    """
    bounds = bounds or {}
    fit_names = [n for n in formula.names if n in fit_names]  # formula order
    if not fit_names:
        return FitResult(False, "Choose at least one parameter to fit.")
    missing = [n for n in formula.names if n not in columns and n not in params]
    if missing:
        return FitResult(False, f"No value for {', '.join(missing)}.")

    y = np.asarray(y, dtype=float)
    n = len(y)
    use = np.ones(n, dtype=bool) if mask is None else np.asarray(mask, dtype=bool).copy()
    use &= np.isfinite(y)
    for name in formula.names:
        if name in columns:
            a = np.asarray(columns[name])
            if np.issubdtype(a.dtype, np.datetime64):
                use &= ~np.isnat(a)
            else:
                use &= np.isfinite(a.astype(float))
    n_used = int(use.sum())
    if n_used <= len(fit_names):
        return FitResult(
            False,
            f"Only {n_used} usable data point(s) in the fit range for {len(fit_names)} "
            "parameter(s). Widen the range or fix some parameters.",
            n_points=n_used,
        )

    p0, lo, hi = [], [], []
    for name in fit_names:
        start = float(params.get(name, 1.0))
        b_lo, b_hi = bounds.get(name, (-np.inf, np.inf))
        if not b_lo < b_hi:
            return FitResult(False, f"The bounds of {name} must have min < max.")
        if not b_lo <= start <= b_hi:
            return FitResult(False, f"The start value of {name} ({start:g}) is outside its bounds.")
        if not np.isfinite(start):
            return FitResult(False, f"The start value of {name} must be a finite number.")
        p0.append(start)
        lo.append(b_lo)
        hi.append(b_hi)
    has_bounds = any(np.isfinite(lo)) or any(np.isfinite(hi))

    func = compile_formula(formula)
    data = {k: np.asarray(v)[use] for k, v in columns.items()}
    y_used = y[use]
    fixed = {k: float(v) for k, v in params.items() if k not in fit_names}

    def args_for(values) -> list:
        given = dict(zip(fit_names, values, strict=True))
        out = []
        for name in formula.names:
            if name in data:
                out.append(data[name])
            elif name in given:
                out.append(given[name])
            else:
                out.append(fixed[name])
        return out

    def model(_x, *values):
        with np.errstate(all="ignore"):
            out = np.asarray(func(*args_for(values)), dtype=complex)
        if out.ndim == 0:
            out = np.full(n_used, out[()])
        out = np.where(np.abs(out.imag) > 0, np.nan, out.real)
        # curve_fit cannot step over NaN: make them very bad instead
        return np.where(np.isfinite(out), out, 1e300)

    kwargs = {"max_nfev": MAX_EVALUATIONS} if has_bounds else {"maxfev": MAX_EVALUATIONS}
    caught: list[str] = []
    try:
        with warnings.catch_warnings(record=True) as wlist:
            warnings.simplefilter("always", OptimizeWarning)
            popt, pcov = curve_fit(
                model,
                np.arange(n_used, dtype=float),
                y_used,
                p0=p0,
                bounds=(lo, hi) if has_bounds else (-np.inf, np.inf),
                **kwargs,
            )
        caught = [str(w.message) for w in wlist if issubclass(w.category, OptimizeWarning)]
    except RuntimeError as e:
        return FitResult(
            False,
            "The fit did not converge "
            f"({_short(e)}). Try other start values, bounds or a smaller range.",
            n_points=n_used,
        )
    except (ValueError, TypeError, FloatingPointError, FormulaError) as e:
        return FitResult(False, f"The fit failed: {_short(e)}", n_points=n_used)

    y_fit = model(None, *popt)
    if not np.all(np.abs(y_fit) < 1e299):
        return FitResult(
            False,
            "The fitted formula is undefined at some data points (NaN, division by zero "
            "or complex). Try other start values or bounds.",
            n_points=n_used,
        )
    residuals = y_used - y_fit
    ss_res = float(np.sum(residuals**2))
    ss_tot = float(np.sum((y_used - y_used.mean()) ** 2))
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else float("nan")
    rmse = float(np.sqrt(ss_res / n_used))

    with np.errstate(invalid="ignore"):
        err = np.sqrt(np.diag(pcov)) if np.ndim(pcov) == 2 else np.full(len(popt), np.nan)
    result_warnings = []
    if caught or not np.all(np.isfinite(err)) or _ill_conditioned(pcov):
        err = np.where(np.isfinite(err), err, np.nan)
        result_warnings.append(
            "The standard errors could not be estimated (parameters may depend on each "
            "other or not affect the curve)."
        )
    values = {**fixed, **dict(zip(fit_names, map(float, popt), strict=True))}
    full_y_fit = np.full(n, np.nan)
    full_y_fit[use] = y_fit
    return FitResult(
        True,
        f"Fit converged with {n_used} points.",
        values=values,
        stderr=dict(zip(fit_names, map(float, err), strict=True)),
        fitted=tuple(fit_names),
        r_squared=r2,
        rmse=rmse,
        n_points=n_used,
        mask=use,
        y_fit=full_y_fit,
        residuals=np.where(use, y - full_y_fit, np.nan),
        warnings=result_warnings,
    )


def _ill_conditioned(pcov) -> bool:
    """True when parameters cannot be told apart (e.g. B and C in A + B*C)."""
    if np.ndim(pcov) != 2 or not np.all(np.isfinite(pcov)) or len(pcov) < 2:
        return False
    d = np.sqrt(np.abs(np.diag(pcov)))
    if np.any(d == 0):
        return True
    corr = pcov / np.outer(d, d)
    return bool(np.max(np.abs(corr - np.eye(len(d)))) > 1 - 1e-9)


def _short(e: Exception) -> str:
    text = str(e).strip()
    return text.splitlines()[0] if text else type(e).__name__
