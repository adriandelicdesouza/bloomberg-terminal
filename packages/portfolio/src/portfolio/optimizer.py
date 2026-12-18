"""Sharpe-improvement optimiser (spec 04, "Portfolio optimizer").

Read-only. Nothing here books a trade, sends an order or changes a holding (D22, D52).

Conventions:

* Returns, covariance, Sharpe, costs and every reported number are Decimal.
* The search for weights uses scipy SLSQP in float64. Its output is rounded to
  ``WEIGHT_DP`` decimal places, then every reported figure and every constraint is
  rebuilt in Decimal from those rounded weights. A solution that breaks a constraint
  after rounding is rejected, and the current book is returned instead.
* Cash is a zero-volatility asset at the risk-free rate. Weights sum to at most 1 and
  the remainder is cash.
* Expected returns are annual. Covariance is annualised (daily x 252).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal

import numpy as np
from scipy.optimize import minimize

from portfolio.statistics import mean, sample_stdev

PERIODS = 252
MIN_HISTORY_DAYS = 252  # spec 04: eligibility is at least 252 trading days
WEIGHT_DP = Decimal("0.0001")
TURNOVER_BUFFER = Decimal("0.0005")  # solver aims this far under the turnover cap
CASH = "CASH"
REPORT_THRESHOLD = Decimal("0.01")  # changes of 1 percentage point or more

# Defaults. Each one is a visible setting in the UI, not a hidden constant.
DEFAULT_MEAN_SHRINK = Decimal(
    "0.5"
)  # fraction of the historical mean removed (toward zero)
DEFAULT_COV_SHRINK = Decimal("0.2")  # weight on the diagonal target (average variance)
DEFAULT_MAX_WEIGHT = Decimal("0.20")
DEFAULT_TURNOVER_CAP = Decimal("0.20")  # one-way, incremental moves only
DEFAULT_MAX_CASH = Decimal("0.20")  # cash cap; the spec sets the rule, not the number
DEFAULT_FX_FEE = Decimal(
    "0.02"
)  # Wealthsimple stated FX fee on USD equities, both sides
MAX_PRICE_AGE_TRADING_DAYS = 3

_ZERO = Decimal(0)
_ONE = Decimal(1)
_TOL = 1e-6


class OptimiserError(ValueError):
    """Raised for inputs that cannot be optimised (shape, bounds, staleness)."""


class StaleDataError(OptimiserError):
    """Raised when a price is too old for the run (data gate)."""


@dataclass(frozen=True)
class ExpectedReturns:
    """Annual expected return per name, with where each value came from."""

    values: Mapping[str, Decimal]
    sources: Mapping[str, str]
    excluded: Mapping[str, str]
    as_of: date


@dataclass(frozen=True)
class Covariance:
    """Annual covariance matrix in the order of ``names``."""

    names: tuple[str, ...]
    matrix: tuple[tuple[Decimal, ...], ...]


@dataclass(frozen=True)
class WeightChange:
    name: str
    current: Decimal
    proposed: Decimal
    delta: Decimal
    reportable: bool


@dataclass(frozen=True)
class Proposal:
    status: str  # "improved" | "no_improvement" | "infeasible"
    weights: Mapping[str, Decimal]
    cash: Decimal
    sharpe: Decimal
    current_sharpe: Decimal
    turnover: Decimal  # one-way, sum of |delta| / 2
    changes: tuple[WeightChange, ...]
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def sharpe_change(self) -> Decimal:
        return self.sharpe - self.current_sharpe


@dataclass(frozen=True)
class SharpeDelta:
    name: str
    action: str  # "trim" | "add" | "exit"
    before: Decimal
    after: Decimal
    change: Decimal


@dataclass(frozen=True)
class PassBar:
    """Pre-registered pass bar (spec 04). Changing it is a spec change."""

    margin: Decimal = Decimal("0.1")  # Sharpe points over each benchmark
    holdout_days: int = 126  # about six months of trading days


DEFAULT_PASS_BAR = PassBar()


@dataclass(frozen=True)
class PassReport:
    status: str  # "pass" | "fail" | "unavailable"
    proposed_sharpe: Decimal | None
    current_sharpe: Decimal | None
    equal_weight_sharpe: Decimal | None
    margin: Decimal
    holdout_days: int


@dataclass(frozen=True)
class CostNote:
    """Estimated cost of changes. A note only; it never enters the screen."""

    fx_fee_total: Decimal | None
    commission_total: Decimal | None
    fx_fee_rate: Decimal
    commission_per_trade: Decimal | None
    trades: int


# ---------------------------------------------------------------- eligibility and gates


def eligible_names(
    history: Mapping[str, Sequence[Decimal]],
    min_days: int = MIN_HISTORY_DAYS,
) -> tuple[tuple[str, ...], dict[str, str]]:
    """Split names into eligible ones and excluded ones with the reason."""
    ok: list[str] = []
    excluded: dict[str, str] = {}
    for name in sorted(history):
        n = len(history[name])
        if n < min_days:
            excluded[name] = f"{n} trading days, needs {min_days}"
        else:
            ok.append(name)
    return tuple(ok), excluded


def _weekdays_between(start: date, end: date) -> int:
    """Weekdays strictly after ``start`` and up to and including ``end``."""
    if end <= start:
        return 0
    count = 0
    day = start + timedelta(days=1)
    while day <= end:
        if day.weekday() < 5:
            count += 1
        day += timedelta(days=1)
    return count


def check_data_gate(latest_price_day: Mapping[str, date], as_of: date) -> None:
    """Refuse the run if any price is more than three trading days old (spec 04).

    Weekdays are used as trading days. Exchange holidays are not modelled, so this
    gate can only be stricter than the spec, never looser.
    """
    stale = {
        name: d
        for name, d in latest_price_day.items()
        if _weekdays_between(d, as_of) > MAX_PRICE_AGE_TRADING_DAYS
    }
    if stale:
        names = ", ".join(sorted(stale))
        raise StaleDataError(
            f"prices older than {MAX_PRICE_AGE_TRADING_DAYS} trading days: {names}"
        )


# ---------------------------------------------------------------- estimates


def estimate_returns(
    history: Mapping[str, Sequence[Decimal]],
    as_of: date,
    views: Mapping[str, tuple[Decimal, str]] | None = None,
    mean_shrink: Decimal = DEFAULT_MEAN_SHRINK,
) -> ExpectedReturns:
    """Annual expected returns: historical mean shrunk toward zero, user views override.

    ``history`` holds daily simple returns per name, aligned by day and already
    restricted to eligible names. ``views`` maps a name to (annual return, label); a
    view replaces the historical value for that name and is labelled as such.
    """
    if not 0 <= mean_shrink <= 1:
        raise OptimiserError("mean_shrink must be between 0 and 1")
    values: dict[str, Decimal] = {}
    sources: dict[str, str] = {}
    for name, rets in history.items():
        if not rets:
            raise OptimiserError(f"no returns for {name}")
        annual = mean(list(rets)) * PERIODS
        values[name] = annual * (_ONE - mean_shrink)
        sources[name] = f"history {len(rets)}d, shrink {mean_shrink}"
    for name, (annual, label) in (views or {}).items():
        if name in values:
            values[name] = annual
            sources[name] = f"user view: {label}"
    return ExpectedReturns(values=values, sources=sources, excluded={}, as_of=as_of)


def estimate_covariance(
    history: Mapping[str, Sequence[Decimal]],
    shrink: Decimal = DEFAULT_COV_SHRINK,
) -> Covariance:
    """Annual sample covariance, shrunk toward a diagonal of the average variance."""
    if not 0 <= shrink <= 1:
        raise OptimiserError("shrink must be between 0 and 1")
    names = tuple(sorted(history))
    if not names:
        raise OptimiserError("no names")
    lengths = {len(history[n]) for n in names}
    if len(lengths) != 1 or min(lengths) < 2:
        raise OptimiserError("histories must be aligned and have at least two days")
    n_obs = lengths.pop()
    centred = {}
    for name in names:
        xs = list(history[name])
        m = mean(xs)
        centred[name] = [x - m for x in xs]
    k = len(names)
    sample = [[_ZERO] * k for _ in range(k)]
    denom = Decimal(n_obs - 1)
    for i, a in enumerate(names):
        for j in range(i, k):
            b = names[j]
            s = sum((x * y for x, y in zip(centred[a], centred[b], strict=True)), _ZERO)
            value = s / denom * PERIODS
            sample[i][j] = value
            sample[j][i] = value
    avg_var = sum((sample[i][i] for i in range(k)), _ZERO) / k
    matrix = []
    for i in range(k):
        row = []
        for j in range(k):
            off = (_ONE - shrink) * sample[i][j]
            if i == j:
                off += shrink * avg_var
            row.append(off)
        matrix.append(tuple(row))
    return Covariance(names=names, matrix=tuple(matrix))


# ---------------------------------------------------------------- Sharpe in Decimal


def _vec(names: Sequence[str], weights: Mapping[str, Decimal]) -> list[Decimal]:
    return [weights.get(n, _ZERO) for n in names]


def portfolio_sharpe(
    mu: ExpectedReturns,
    cov: Covariance,
    rf: Decimal,
    weights: Mapping[str, Decimal],
) -> Decimal:
    """Sharpe of the book. Cash earns ``rf`` with no volatility, so no excess."""
    names = cov.names
    w = _vec(names, weights)
    excess = sum((w[i] * (mu.values[n] - rf) for i, n in enumerate(names)), _ZERO)
    var = _ZERO
    for i in range(len(names)):
        if w[i] == 0:
            continue
        row = cov.matrix[i]
        var += w[i] * sum((row[j] * w[j] for j in range(len(names))), _ZERO)
    if var <= 0:
        return _ZERO
    return excess / var.sqrt()


def what_if(
    mu: ExpectedReturns,
    cov: Covariance,
    rf: Decimal,
    weights: Mapping[str, Decimal],
    name: str,
    delta: Decimal,
) -> SharpeDelta:
    """Sharpe change for a trim (delta < 0), add (delta > 0) or exit (delta = -w).

    The other weights stay fixed; cash absorbs the difference.
    """
    if name not in cov.names:
        raise OptimiserError(f"{name} is not in the covariance set")
    current = weights.get(name, _ZERO)
    new = current + delta
    if new < 0:
        raise OptimiserError("weight cannot go below zero")
    if new == 0 and current > 0:
        action = "exit"
    elif delta < 0:
        action = "trim"
    else:
        action = "add"
    before = portfolio_sharpe(mu, cov, rf, weights)
    changed = dict(weights)
    changed[name] = new
    after = portfolio_sharpe(mu, cov, rf, changed)
    return SharpeDelta(
        name=name, action=action, before=before, after=after, change=after - before
    )


# ---------------------------------------------------------------- optimiser


def _round_w(x: float) -> Decimal:
    return Decimal(repr(max(0.0, x))).quantize(WEIGHT_DP, rounding=ROUND_HALF_EVEN)


def optimise_weights(
    mu: ExpectedReturns,
    cov: Covariance,
    rf: Decimal,
    current: Mapping[str, Decimal],
    max_weight: Decimal = DEFAULT_MAX_WEIGHT,
    max_cash: Decimal = DEFAULT_MAX_CASH,
    turnover_cap: Decimal | None = DEFAULT_TURNOVER_CAP,
) -> Proposal:
    """Maximise Sharpe over long-only weights with a per-name cap and a cash bound.

    ``turnover_cap`` limits one-way incremental moves from ``current``. Pass None for
    the full-rebuild view, which is not subject to the cap (spec 04).
    """
    names = cov.names
    n = len(names)
    if n == 0:
        raise OptimiserError("no names to optimise")
    if not (_ZERO < max_weight <= _ONE):
        raise OptimiserError("max_weight must be in (0, 1]")
    if not (_ZERO <= max_cash <= _ONE):
        raise OptimiserError("max_cash must be in [0, 1]")
    if sum(current.values(), _ZERO) > _ONE + Decimal("1e-9"):
        raise OptimiserError("current weights sum to more than 1")

    current_w = {n_: current.get(n_, _ZERO) for n_ in names}
    current_sharpe = portfolio_sharpe(mu, cov, rf, current_w)
    current_cash = _ONE - sum(current_w.values(), _ZERO)

    e = np.array([float(mu.values[x] - rf) for x in names])
    s = np.array([[float(v) for v in row] for row in cov.matrix])
    w_cur = np.array([float(current_w[x]) for x in names])  # the real book
    w0 = w_cur.copy()
    if w0.sum() <= 1e-12:
        w0 = np.full(n, min(1.0 / n, float(max_weight)))
    w0 = np.clip(w0, 0.0, float(max_weight))  # start point only
    # The solver aims a little under the cap, so weights rounded to WEIGHT_DP still
    # sit inside it. The reported check below uses the cap itself.
    cap_turn = (
        max(float(turnover_cap) - float(TURNOVER_BUFFER), 0.0)
        if turnover_cap is not None
        else None
    )
    use_turn = cap_turn is not None
    notes: list[str] = []

    def unpack(x: np.ndarray) -> np.ndarray:
        return x[:n]

    def objective(x: np.ndarray) -> float:
        w = unpack(x)
        v = float(w @ s @ w)
        return -float(w @ e) / math.sqrt(max(v, 1e-12))

    def gradient(x: np.ndarray) -> np.ndarray:
        w = unpack(x)
        v = max(float(w @ s @ w), 1e-12)
        num = float(w @ e)
        g = -(e / math.sqrt(v) - num * (s @ w) / v**1.5)
        return np.concatenate([g, np.zeros(n)]) if use_turn else g

    constraints: list[dict] = [
        {"type": "ineq", "fun": lambda x: 1.0 - unpack(x).sum()},
        {"type": "ineq", "fun": lambda x: unpack(x).sum() - (1.0 - float(max_cash))},
    ]
    if use_turn:

        def _t(x: np.ndarray) -> np.ndarray:
            return x[n:]

        def _d(x: np.ndarray) -> np.ndarray:
            return unpack(x) - w_cur

        constraints += [
            {"type": "ineq", "fun": lambda x: _t(x) - _d(x)},
            {"type": "ineq", "fun": lambda x: _t(x) + _d(x)},
            {"type": "ineq", "fun": lambda x: cap_turn - _t(x).sum() / 2.0},
        ]
        x0 = np.concatenate([w0, np.zeros(n)])
        bounds = [(0.0, float(max_weight))] * n + [(0.0, 1.0)] * n
    else:
        x0 = w0
        bounds = [(0.0, float(max_weight))] * n

    def _solve(start: np.ndarray):
        return minimize(
            objective,
            start,
            jac=gradient,
            method="SLSQP",
            bounds=bounds,
            constraints=constraints,
            options={"maxiter": 500, "ftol": 1e-12},
        )

    # Several starts: the current book, an equal split capped, and a cash-heavy start.
    starts = [x0]
    eq = np.full(n, min(1.0 / n, float(max_weight)))
    starts.append(np.concatenate([eq, np.zeros(n)]) if use_turn else eq)
    cash_heavy = np.full(n, 0.5 * min(1.0 / n, float(max_weight)))
    starts.append(np.concatenate([cash_heavy, np.zeros(n)]) if use_turn else cash_heavy)
    best = None
    best_obj = math.inf
    for start in starts:
        candidate = _solve(start)
        x = candidate.x
        if not np.all(np.isfinite(x)):
            continue
        if not _feasible(x, n, use_turn, w_cur, cap_turn, float(max_weight)):
            continue
        value = objective(x)
        if value < best_obj:
            best, best_obj = candidate, value
    result = best
    if result is None:
        notes.append("solver returned no finite solution")
        return _keep_current(
            names, current_w, current_cash, current_sharpe, notes, "infeasible"
        )

    weights = {names[i]: _round_w(float(result.x[i])) for i in range(n)}
    total = sum(weights.values(), _ZERO)
    if total > _ONE:
        scale = _ONE / total
        weights = {
            k: (v * scale).quantize(WEIGHT_DP, rounding=ROUND_HALF_EVEN)
            for k, v in weights.items()
        }
    cash = _ONE - sum(weights.values(), _ZERO)
    turnover = sum((abs(weights[x] - current_w[x]) for x in names), _ZERO) / 2

    breaches = []
    if not all(_ZERO <= weights[x] <= max_weight for x in names):
        breaches.append("weight cap")
    if not (_ZERO <= cash <= max_cash):
        breaches.append("cash bound")
    if turnover_cap is not None and turnover > turnover_cap + Decimal("0.0001"):
        breaches.append(f"turnover {turnover} above cap {turnover_cap}")
    feasible = not breaches
    if not feasible:
        notes.append("solution violated " + ", ".join(breaches) + "; current book kept")
        return _keep_current(
            names, current_w, current_cash, current_sharpe, notes, "infeasible"
        )

    sharpe = portfolio_sharpe(mu, cov, rf, weights)
    current_ok = all(_ZERO <= current_w[x] <= max_weight for x in names) and (
        _ZERO <= current_cash <= max_cash
    )
    if not current_ok:
        notes.append(
            "current book breaks the weight or cash limit; limit-fixing proposal"
        )
    elif sharpe <= current_sharpe:
        notes.append("no weights beat the current Sharpe under these constraints")
        return _keep_current(
            names, current_w, current_cash, current_sharpe, notes, "no_improvement"
        )

    if sharpe <= current_sharpe and current_ok:
        pass  # unreachable: handled above, kept for clarity of the keep-current path
    return Proposal(
        status="improved"
        if sharpe > current_sharpe or not current_ok
        else "no_improvement",
        weights=weights,
        cash=cash,
        sharpe=sharpe,
        current_sharpe=current_sharpe,
        turnover=turnover,
        changes=_changes(names, current_w, weights, current_cash, cash),
        notes=tuple(notes),
    )


def _feasible(
    x: np.ndarray,
    n: int,
    use_turn: bool,
    w0: np.ndarray,
    cap_turn: float | None,
    max_w: float,
) -> bool:
    """Bounds, budget and turnover hold at this solver point (float tolerance)."""
    w = x[:n]
    if w.min() < -1e-9 or w.max() > max_w + 1e-9 or w.sum() > 1 + 1e-9:
        return False
    if use_turn and cap_turn is not None:
        return float(np.abs(w - w0).sum()) / 2 <= cap_turn + 1e-6
    return True


def _keep_current(
    names: Sequence[str],
    current_w: Mapping[str, Decimal],
    current_cash: Decimal,
    current_sharpe: Decimal,
    notes: list[str],
    status: str,
) -> Proposal:
    return Proposal(
        status=status,
        weights=dict(current_w),
        cash=current_cash,
        sharpe=current_sharpe,
        current_sharpe=current_sharpe,
        turnover=_ZERO,
        changes=_changes(names, current_w, current_w, current_cash, current_cash),
        notes=tuple(notes),
    )


def _changes(
    names: Sequence[str],
    current_w: Mapping[str, Decimal],
    proposed_w: Mapping[str, Decimal],
    current_cash: Decimal,
    proposed_cash: Decimal,
) -> tuple[WeightChange, ...]:
    rows = []
    for x in names:
        cur, new = current_w[x], proposed_w[x]
        rows.append(
            WeightChange(x, cur, new, new - cur, abs(new - cur) >= REPORT_THRESHOLD)
        )
    rows.append(
        WeightChange(
            CASH,
            current_cash,
            proposed_cash,
            proposed_cash - current_cash,
            abs(proposed_cash - current_cash) >= REPORT_THRESHOLD,
        )
    )
    return tuple(rows)


# ---------------------------------------------------------------- validation


def validate(
    proposed: Mapping[str, Decimal],
    current: Mapping[str, Decimal],
    holdout: Mapping[str, Sequence[Decimal]],
    rf_annual: Decimal,
    bar: PassBar = DEFAULT_PASS_BAR,
) -> PassReport:
    """Holdout test against the pre-registered pass bar.

    The proposal passes only if its holdout Sharpe beats both the current book and an
    equal-weight book over the same names, each by at least ``bar.margin``. Cash in
    each book earns the daily risk-free rate.
    """
    names = tuple(sorted(holdout))
    days = {len(holdout[n]) for n in names}
    if not names or len(days) != 1 or days.pop() < bar.holdout_days:
        return PassReport("unavailable", None, None, None, bar.margin, bar.holdout_days)
    n_days = len(holdout[names[0]])
    rf_d = rf_annual / PERIODS

    equal = {n: _ONE / len(names) for n in names}
    books = {
        "proposed": proposed,
        "current": current,
        "equal": equal,
    }
    sharpes: dict[str, Decimal] = {}
    for label, book in books.items():
        series = []
        for t in range(n_days):
            r = sum((book.get(n, _ZERO) * holdout[n][t] for n in names), _ZERO)
            cash_w = _ONE - sum(book.get(n, _ZERO) for n in names)
            series.append(r + cash_w * rf_d)
        excess = [x - rf_d for x in series]
        sd = sample_stdev(excess)
        sharpes[label] = (
            _ZERO if sd == 0 else mean(excess) / sd * Decimal(PERIODS).sqrt()
        )

    proposed_s, current_s, equal_s = (
        sharpes["proposed"],
        sharpes["current"],
        sharpes["equal"],
    )
    passed = proposed_s - current_s >= bar.margin and proposed_s - equal_s >= bar.margin
    return PassReport(
        status="pass" if passed else "fail",
        proposed_sharpe=proposed_s,
        current_sharpe=current_s,
        equal_weight_sharpe=equal_s,
        margin=bar.margin,
        holdout_days=n_days,
    )


# ---------------------------------------------------------------- cost note


def cost_note(
    weight_changes: Mapping[str, Decimal],
    nav: Decimal,
    usd_names: set[str],
    fx_fee_rate: Decimal | None = DEFAULT_FX_FEE,
    commission_per_trade: Decimal | None = None,
) -> CostNote:
    """Estimated cost of the changes, shown beside a proposal, never in the screen.

    The FX fee applies to every buy and sell of a USD equity (both sides, per Adrian,
    2026-12-18). Commission is user-entered; with none, the total is None.
    """
    trades = [(x, abs(d)) for x, d in weight_changes.items() if d != 0 and x != CASH]
    fx_total: Decimal | None = None
    if fx_fee_rate is not None:
        fx_total = sum(
            (nav * d * fx_fee_rate for x, d in trades if x in usd_names),
            _ZERO,
        )
    commission_total = (
        commission_per_trade * len(trades) if commission_per_trade is not None else None
    )
    return CostNote(
        fx_fee_total=fx_total,
        commission_total=commission_total,
        fx_fee_rate=fx_fee_rate if fx_fee_rate is not None else _ZERO,
        commission_per_trade=commission_per_trade,
        trades=len(trades),
    )


def full_rebuild(
    mu: ExpectedReturns,
    cov: Covariance,
    rf: Decimal,
    max_weight: Decimal = DEFAULT_MAX_WEIGHT,
    max_cash: Decimal = DEFAULT_MAX_CASH,
) -> Proposal:
    """Complete target book from scratch. Not subject to the turnover cap (spec 04).

    The turnover in the result is the cost of building the whole book from cash.
    """
    return optimise_weights(
        mu, cov, rf, {}, max_weight=max_weight, max_cash=max_cash, turnover_cap=None
    )
