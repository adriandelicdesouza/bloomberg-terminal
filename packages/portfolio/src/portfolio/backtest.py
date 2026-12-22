"""Equity backtest of a fixed rule over stored daily prices (spec 04, issue #722).

Research only. Nothing here books a trade, writes to the portfolio or sends an order
(D11, D22, D52). All money and return arithmetic is Decimal.

No-lookahead contract:

* A rule sees ``history``, a tuple of the bars up to and including day ``t``, and
  nothing else. The engine builds that slice itself, so a rule cannot read a later
  price.
* The weight chosen at the close of day ``t`` is held over the return from close ``t``
  to close ``t+1``. It is traded at close ``t``, the same bar the signal used.
* Weights are long-only, in ``[0, 1]``. The remainder is cash, which earns nothing
  (the risk-free rate is a separate input, default 0).

Costs (spec 04, "Trading cost model"):

* ``fx_fee`` is charged on the traded fraction of NAV, on both buys and sells. The
  default is 2%, the broker's stated FX fee on USD equities.
* ``commission`` is a fraction of NAV per trade. It defaults to 0 and is reported as
  "not set". No commission is assumed.

Every result states its data vintage (source, retrieval time, first and last price day)
and the cost assumptions it used.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Protocol

from portfolio.statistics import max_drawdown, mean, sample_stdev

PERIODS = 252
DEFAULT_FX_FEE = Decimal("0.02")
_ZERO = Decimal(0)
_ONE = Decimal(1)


class BacktestError(ValueError):
    """Raised for inputs that cannot be backtested (gaps, bad prices, too short)."""


@dataclass(frozen=True)
class PriceBar:
    day: date
    close: Decimal


@dataclass(frozen=True)
class PriceSeries:
    """Stored daily closes and provenance. ``retrieved_at`` is the fetch time."""

    instrument: str
    bars: tuple[PriceBar, ...]
    source: str
    retrieved_at: datetime
    adjusted: bool = False  # True only if the stored series is dividend-adjusted


class Rule(Protocol):
    """A fixed rule. ``weight`` maps history up to day t to a weight in [0, 1]."""

    name: str

    def weight(self, history: Sequence[PriceBar]) -> Decimal: ...


@dataclass(frozen=True)
class BuyAndHold:
    name: str = "buy_and_hold"

    def weight(self, history: Sequence[PriceBar]) -> Decimal:
        return _ONE


@dataclass(frozen=True)
class SmaCross:
    """Long when the fast simple moving average of closes is above the slow one."""

    fast: int = 50
    slow: int = 200
    name: str = "sma_cross"

    def __post_init__(self) -> None:
        if not 0 < self.fast < self.slow:
            raise BacktestError("SmaCross needs 0 < fast < slow")

    def weight(self, history: Sequence[PriceBar]) -> Decimal:
        if len(history) < self.slow:
            return _ZERO  # warm-up: stay in cash, never guess
        closes = [b.close for b in history]
        fast = mean(closes[-self.fast :])
        slow = mean(closes[-self.slow :])
        return _ONE if fast > slow else _ZERO


@dataclass(frozen=True)
class Costs:
    fx_fee: Decimal = DEFAULT_FX_FEE
    commission: Decimal | None = None  # fraction of NAV per trade; None = not set (0)

    @property
    def commission_used(self) -> Decimal:
        return self.commission if self.commission is not None else _ZERO


@dataclass(frozen=True)
class DayRecord:
    day: date
    weight: Decimal  # target weight decided at this day's close
    turnover: Decimal  # |weight - previous weight|
    cost: Decimal  # cost as a fraction of NAV, charged at this close


@dataclass(frozen=True)
class BacktestResult:
    rule: str
    instrument: str
    start: date
    end: date
    net_total_return: Decimal
    gross_total_return: Decimal
    net_sharpe: Decimal | None  # None when fewer than two daily returns
    max_drawdown: Decimal  # <= 0
    drawdown_peak: date
    drawdown_trough: date
    trades: int
    total_cost: Decimal  # sum of cost fractions, not compounded
    days: tuple[DayRecord, ...] = field(repr=False)
    net_index: tuple[tuple[date, Decimal], ...] = field(repr=False)
    data_source: str
    data_retrieved_at: datetime
    data_adjusted: bool
    cost_assumptions: dict[str, str]


def _validate(series: PriceSeries) -> None:
    if len(series.bars) < 2:
        raise BacktestError("need at least two daily closes")
    for prev, cur in zip(series.bars, series.bars[1:], strict=False):
        if cur.day <= prev.day:
            raise BacktestError("price days must be strictly increasing")
    for bar in series.bars:
        if bar.close is None or bar.close <= _ZERO:
            raise BacktestError(f"non-positive close on {bar.day}")


def run_backtest(
    series: PriceSeries,
    rule: Rule,
    costs: Costs = Costs(),
    rf_annual: Decimal = _ZERO,
) -> BacktestResult:
    """Run ``rule`` over ``series`` with no lookahead. Returns Decimal statistics."""
    _validate(series)
    bars = series.bars
    fee = costs.fx_fee
    commission = costs.commission_used

    net_nav = _ONE
    gross_nav = _ONE
    prev_w = _ZERO
    trades = 0
    total_cost = _ZERO
    days: list[DayRecord] = []
    net_index: list[tuple[date, Decimal]] = [(bars[0].day, _ONE)]
    daily_net: list[Decimal] = []

    for i in range(len(bars) - 1):
        # The rule sees only bars[0..i]. A slice copy cannot reach later bars.
        w = rule.weight(bars[: i + 1])
        if w < _ZERO or w > _ONE:
            raise BacktestError(f"rule {rule.name} returned weight {w} outside [0, 1]")
        turnover = abs(w - prev_w)
        cost = _ZERO
        if turnover > _ZERO:
            trades += 1
            cost = turnover * fee + commission
        net_nav *= _ONE - cost
        total_cost += cost
        asset_ret = bars[i + 1].close / bars[i].close - _ONE
        held = w * asset_ret
        net_nav_prev = net_nav
        net_nav *= _ONE + held
        gross_nav *= _ONE + held  # gross ignores costs, same weights
        daily_net.append(net_nav / net_nav_prev - _ONE)
        net_index.append((bars[i + 1].day, net_nav))
        days.append(DayRecord(bars[i].day, w, turnover, cost))
        prev_w = w

    sharpe = _sharpe(daily_net, rf_annual)
    worst, peak_day, trough_day, _current = max_drawdown(net_index)
    return BacktestResult(
        rule=rule.name,
        instrument=series.instrument,
        start=bars[0].day,
        end=bars[-1].day,
        net_total_return=net_nav - _ONE,
        gross_total_return=gross_nav - _ONE,
        net_sharpe=sharpe,
        max_drawdown=worst,
        drawdown_peak=peak_day,
        drawdown_trough=trough_day,
        trades=trades,
        total_cost=total_cost,
        days=tuple(days),
        net_index=tuple(net_index),
        data_source=series.source,
        data_retrieved_at=series.retrieved_at,
        data_adjusted=series.adjusted,
        cost_assumptions={
            "fx_fee_per_side": str(fee),
            "commission_per_trade": (
                str(costs.commission) if costs.commission is not None else "not set"
            ),
            "rf_annual": str(rf_annual),
            "execution": "traded at the close that produced the signal",
        },
    )


def _sharpe(daily: Sequence[Decimal], rf_annual: Decimal) -> Decimal | None:
    if len(daily) < 2:
        return None
    rf_d = rf_annual / PERIODS
    excess = [r - rf_d for r in daily]
    sd = sample_stdev(excess)
    if sd == _ZERO:
        return None
    return mean(excess) / sd * Decimal(PERIODS).sqrt()
