"""Out-of-sample validation of a daily signal over 5, 10 and 20 trading days, with costs.

Conventions
- A signal value dated t is known at the close of t and acted on at that close. The position is
  held for `horizon` trading days, so the return is close[t + h] / close[t] - 1 (no look-ahead).
- sign(signal) is the position: +1 long, -1 short. Zero, NaN or a missing date means flat: no
  trade, and the observation is excluded from every statistic.
- Observations are taken every `horizon` trading days, so holding windows do not overlap and the
  hit rates are not inflated by shared returns.
- `cost_bps` is charged on each side of a trade, so one round trip costs 2 * cost_bps.
- Out of sample: only observations from `oos_start` onward are scored. The signal must be fixed
  before that date. Nothing in this module fits parameters, so there is no in-sample step to leak.
"""

from __future__ import annotations

import math
from bisect import bisect_left
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

DEFAULT_HORIZONS = (5, 10, 20)


@dataclass(frozen=True)
class DailyCloses:
    """One ticker's daily closes, one per trading day, dates strictly ascending."""

    ticker: str
    dates: tuple[date, ...]
    closes: tuple[float, ...]

    def __post_init__(self) -> None:
        if len(self.dates) != len(self.closes):
            raise ValueError(f"{self.ticker}: dates and closes differ in length")
        if any(b <= a for a, b in zip(self.dates, self.dates[1:], strict=False)):
            raise ValueError(f"{self.ticker}: dates must be strictly ascending")
        if any(not c > 0 for c in self.closes):
            raise ValueError(f"{self.ticker}: closes must be positive")


@dataclass(frozen=True)
class HorizonResult:
    horizon: int
    n_trades: int
    hit_rate: float | None  # share of trades with a positive gross return
    mean_return: float | None  # mean gross return per trade, signed by the position
    cost_adjusted_return: float | None  # mean return per trade after round-trip costs
    round_trip_cost: float  # decimal, e.g. 0.002 for 10 bps per side


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def score_signal(
    prices: Sequence[DailyCloses],
    signals: Mapping[str, Mapping[date, float]],
    *,
    oos_start: date,
    horizons: Sequence[int] = DEFAULT_HORIZONS,
    cost_bps: float = 10.0,
) -> dict[int, HorizonResult]:
    """Score each horizon, pooling trades across the tickers that have a signal.

    `signals` maps ticker -> {date: value}. A ticker with no entry is not traded.
    """
    if any(h < 1 for h in horizons):
        raise ValueError("horizons must be positive trading-day counts")
    if cost_bps < 0:
        raise ValueError("cost_bps must be non-negative")
    round_trip = 2 * cost_bps / 10_000

    by_ticker = {p.ticker: p for p in prices}
    unknown = set(signals) - set(by_ticker)
    if unknown:
        raise KeyError(f"signals without price history: {sorted(unknown)}")

    results: dict[int, HorizonResult] = {}
    for h in horizons:
        gross: list[float] = []
        for ticker, sig in signals.items():
            series = by_ticker[ticker]
            n = len(series.dates)
            # Non-overlapping anchors, starting at the first date inside the out-of-sample window.
            for i in range(bisect_left(series.dates, oos_start), n - h, h):
                value = sig.get(series.dates[i])
                if value is None or math.isnan(value) or value == 0:
                    continue
                direction = 1.0 if value > 0 else -1.0
                gross.append(direction * (series.closes[i + h] / series.closes[i] - 1.0))

        mean_gross = _mean(gross)
        results[h] = HorizonResult(
            horizon=h,
            n_trades=len(gross),
            hit_rate=(sum(r > 0 for r in gross) / len(gross)) if gross else None,
            mean_return=mean_gross,
            cost_adjusted_return=None if mean_gross is None else mean_gross - round_trip,
            round_trip_cost=round_trip,
        )
    return results
