"""Portfolio statistics: returns, risk and risk-adjusted ratios (PORT tab 2).

Pure Decimal arithmetic, no I/O. The caller supplies NAV points and external flows;
this module builds the time-weighted daily return, then the statistics on it.

Conventions (stated on the page, not hidden):

* Daily return ``r_t = (NAV_t - F_t - NAV_{t-1}) / NAV_{t-1}``, where ``F_t`` is the
  net external cash flow (deposits in, withdrawals out) on day ``t``. Flows are removed,
  so a deposit is not a gain.
* ``PERIODS`` = 252 trading days per year. Annualised volatility is ``sd * sqrt(252)``.
* Risk-free rate: an annual input, converted to a daily rate by simple division.
* Sharpe = (mean r - rf_d) / sd(r) * sqrt(252), sample standard deviation.
* Sortino = (mean r - rf_d) / downside deviation * sqrt(252). Downside deviation is
  ``sqrt(mean(min(0, r - rf_d)^2))`` over all observations (Sortino and Price form).
* Maximum drawdown: the largest fall of the time-weighted wealth index from a prior
  peak to a later trough, ``min(W_t / max(W_s, s <= t) - 1)``.
* CAGR = W_end ** (252 / n) - 1 over ``n`` daily returns.
* Calmar = CAGR / |max drawdown|.
* Historical 1-day VaR at 95%: the 5th percentile of daily returns (interpolated).

Ratios need at least ``MIN_OBS`` returns; below that they are None (unavailable), never
guessed. The same applies to correlation and beta with fewer overlapping days.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

PERIODS = 252
MIN_OBS = 20
_ZERO = Decimal(0)
_ONE = Decimal(1)
_SQRT_PERIODS = Decimal(PERIODS).sqrt()


@dataclass(frozen=True)
class DayReturn:
    day: date
    ret: Decimal


def trading_days(
    nav: Sequence[tuple[date, Decimal]], flows: Mapping[date, Decimal]
) -> tuple[list[tuple[date, Decimal]], dict[date, Decimal]]:
    """Keep only active funded trading days: NAV above zero, Monday to Friday.

    Days before the first funded day (zero NAV) and weekend rows are dropped. A flow
    that falls on a dropped day moves to the next kept day, so it is still removed
    from that day's return. Flows on or before the first kept day are not used.
    """
    kept = [(d, v) for d, v in nav if v > _ZERO and d.weekday() < 5]
    if not kept:
        return [], {}
    first = kept[0][0]
    days = [d for d, _ in kept]
    out: dict[date, Decimal] = {}
    for day, amount in flows.items():
        if day <= first:
            continue
        target = next((d for d in days if d >= day), None)
        if target is not None:
            out[target] = out.get(target, _ZERO) + amount
    return kept, out


def daily_returns(
    nav: Sequence[tuple[date, Decimal]], flows: Mapping[date, Decimal]
) -> list[DayReturn]:
    """Time-weighted daily returns from NAV points sorted by date.

    A day after a zero NAV has no defined return and is skipped.
    """
    out: list[DayReturn] = []
    for (_, n0), (d1, n1) in zip(nav, nav[1:], strict=False):
        if n0 == 0:
            continue
        external = flows.get(d1, _ZERO)
        out.append(DayReturn(d1, (n1 - external - n0) / n0))
    return out


def wealth_index(
    start: date, returns: Sequence[DayReturn]
) -> list[tuple[date, Decimal]]:
    """Growth of 1 from ``start``: one point per return, plus the starting point."""
    w = _ONE
    points = [(start, w)]
    for r in returns:
        w = w * (_ONE + r.ret)
        points.append((r.day, w))
    return points


def max_drawdown(
    index: Sequence[tuple[date, Decimal]],
) -> tuple[Decimal, date, date, Decimal]:
    """``(worst, peak, trough, current)``: worst <= 0, current = W_end/peak - 1."""
    peak = index[0][1]
    peak_day = index[0][0]
    worst = _ZERO
    worst_peak = worst_trough = index[0][0]
    for day, value in index:
        if value > peak:
            peak = value
            peak_day = day
        drawdown = value / peak - _ONE
        if drawdown < worst:
            worst = drawdown
            worst_peak = peak_day
            worst_trough = day
    current = index[-1][1] / peak - _ONE
    return worst, worst_peak, worst_trough, current


def mean(xs: Sequence[Decimal]) -> Decimal:
    return sum(xs, _ZERO) / len(xs)


def sample_stdev(xs: Sequence[Decimal]) -> Decimal:
    m = mean(xs)
    return (sum(((x - m) ** 2 for x in xs), _ZERO) / (len(xs) - 1)).sqrt()


def downside_deviation(xs: Sequence[Decimal], target: Decimal) -> Decimal:
    return (sum((min(_ZERO, x - target) ** 2 for x in xs), _ZERO) / len(xs)).sqrt()


def percentile(sorted_xs: Sequence[Decimal], q: Decimal) -> Decimal:
    """Linear interpolation between order statistics; ``sorted_xs`` ascending."""
    pos = q * (len(sorted_xs) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(sorted_xs) - 1)
    frac = pos - lo
    return sorted_xs[lo] + (sorted_xs[hi] - sorted_xs[lo]) * frac


@dataclass(frozen=True)
class Summary:
    n: int
    total_return: Decimal
    cagr: Decimal | None
    volatility: Decimal | None
    sharpe: Decimal | None
    sortino: Decimal | None
    max_drawdown: Decimal
    peak_day: date
    trough_day: date
    current_drawdown: Decimal
    calmar: Decimal | None
    best_day: Decimal
    worst_day: Decimal
    pct_positive: Decimal
    var_95: Decimal | None


def summarise(
    start: date, returns: Sequence[DayReturn], rf_annual: Decimal
) -> Summary | None:
    """All portfolio statistics, or None when there are no returns at all."""
    if not returns:
        return None
    xs = [r.ret for r in returns]
    n = len(xs)
    index = wealth_index(start, returns)
    total = index[-1][1] - _ONE
    worst, peak_day, trough_day, current = max_drawdown(index)
    ratios_ok = n >= MIN_OBS
    rf_d = rf_annual / PERIODS

    cagr = vol = sharpe = sortino = calmar = var95 = None
    if ratios_ok:
        cagr = index[-1][1] ** (Decimal(PERIODS) / n) - _ONE
        sd = sample_stdev(xs)
        vol = sd * _SQRT_PERIODS
        excess = mean(xs) - rf_d
        if sd > 0:
            sharpe = excess / sd * _SQRT_PERIODS
        dd = downside_deviation(xs, rf_d)
        if dd > 0:
            sortino = excess / dd * _SQRT_PERIODS
        if worst < 0:
            calmar = cagr / -worst
        var95 = -percentile(sorted(xs), Decimal("0.05"))

    return Summary(
        n=n,
        total_return=total,
        cagr=cagr,
        volatility=vol,
        sharpe=sharpe,
        sortino=sortino,
        max_drawdown=worst,
        peak_day=peak_day,
        trough_day=trough_day,
        current_drawdown=current,
        calmar=calmar,
        best_day=max(xs),
        worst_day=min(xs),
        pct_positive=Decimal(sum(1 for x in xs if x > 0)) / n,
        var_95=var95,
    )


def pair_stats(
    a: Mapping[date, Decimal], b: Mapping[date, Decimal]
) -> tuple[Decimal | None, Decimal | None, int]:
    """``(correlation, beta of a on b, overlap)`` over the days both series have.

    Correlation and beta are None below ``MIN_OBS`` overlapping days, or when either
    series has no variation.
    """
    days = sorted(set(a) & set(b))
    overlap = len(days)
    if overlap < MIN_OBS:
        return None, None, overlap
    xa = [a[d] for d in days]
    xb = [b[d] for d in days]
    ma, mb = mean(xa), mean(xb)
    cov = sum(((x - ma) * (y - mb) for x, y in zip(xa, xb, strict=True)), _ZERO) / (
        overlap - 1
    )
    var_a = sum(((x - ma) ** 2 for x in xa), _ZERO) / (overlap - 1)
    var_b = sum(((y - mb) ** 2 for y in xb), _ZERO) / (overlap - 1)
    if var_a == 0 or var_b == 0:
        return None, None, overlap
    corr = cov / (var_a.sqrt() * var_b.sqrt())
    beta = cov / var_b
    return corr, beta, overlap


@dataclass(frozen=True)
class Relative:
    """Active statistics of a portfolio against a benchmark, over shared days."""

    n: int
    alpha: Decimal | None  # Jensen's alpha, annualised
    tracking_error: Decimal | None  # sd of active return, annualised
    information_ratio: Decimal | None  # annualised mean active return / tracking error


def relative_stats(
    port: Mapping[date, Decimal], bench: Mapping[date, Decimal], rf_annual: Decimal
) -> Relative:
    """Alpha, tracking error and information ratio against ``bench``.

    * Jensen's alpha = (mean(rp - rf_d) - beta * mean(rb - rf_d)) * 252.
    * Active return = rp - rb; tracking error = sd(active) * sqrt(252).
    * Information ratio = mean(active) * 252 / tracking error.

    Below ``MIN_OBS`` shared days, or with no variation, a value is None.
    """
    days = sorted(set(port) & set(bench))
    n = len(days)
    if n < MIN_OBS:
        return Relative(n, None, None, None)
    rf_d = rf_annual / PERIODS
    rp = [port[d] for d in days]
    rb = [bench[d] for d in days]
    _, beta, _ = pair_stats(port, bench)
    alpha = None
    if beta is not None:
        alpha = (
            mean([x - rf_d for x in rp]) - beta * mean([y - rf_d for y in rb])
        ) * PERIODS
    active = [x - y for x, y in zip(rp, rb, strict=True)]
    te_d = sample_stdev(active)
    if te_d == 0:
        return Relative(n, alpha, None, None)
    te = te_d * _SQRT_PERIODS
    return Relative(n, alpha, te, mean(active) * PERIODS / te)


def drawdown_series(
    index: Sequence[tuple[date, Decimal]],
) -> list[tuple[date, Decimal]]:
    """Drawdown from the running peak of a wealth index, per index point (<= 0)."""
    out: list[tuple[date, Decimal]] = []
    peak = _ZERO
    for day, w in index:
        peak = max(peak, w)
        out.append((day, w / peak - _ONE if peak > 0 else _ZERO))
    return out


def attribute_pnl(
    items: Sequence[tuple[str, Decimal]],
) -> list[tuple[str, Decimal, Decimal | None]]:
    """P&L by group: ``(group, pnl, share of gross absolute P&L)``, largest first.

    ``items`` are ``(group, pnl_usd)``. The share is None when gross P&L is zero.
    """
    by_group: dict[str, Decimal] = {}
    for group, pnl in items:
        by_group[group] = by_group.get(group, _ZERO) + pnl
    gross = sum((abs(v) for v in by_group.values()), _ZERO)
    rows = [(g, v, (v / gross if gross else None)) for g, v in by_group.items()]
    return sorted(rows, key=lambda r: abs(r[1]), reverse=True)
