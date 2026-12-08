"""Out-of-sample calibration of the DCF belief width (issue #8, blocker #36).

Protocol, fixed before any data is fetched (see docs/CALIBRATION_PROTOCOL.md):

1. The basket is config/calibration_basket.json. Its tickers are sorted; even positions form the
   development set and odd positions the held-out set.
2. On the development set only, the belief width is swept and the smallest width whose central
   80% band covers at least `target` of realised outcomes is chosen. If none reaches the target,
   the largest swept width is chosen and the result is flagged.
3. The chosen width is then evaluated once on the held-out set. Its coverage gets a 95% interval
   from a bootstrap that resamples companies (not forecasts), because forecasts from one company
   overlap across horizons.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from nd_geometry.backtest import BacktestResult


def split(tickers: Sequence[str]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Development (even positions) and held-out (odd positions) of the sorted, unique tickers."""
    ordered = sorted({t.upper() for t in tickers})
    return tuple(ordered[0::2]), tuple(ordered[1::2])


@dataclass(frozen=True)
class WidthChoice:
    width: float
    coverage_80: float
    target_met: bool


def choose_width(
    sweep: Sequence[tuple[float, float]], target: float = 0.8
) -> WidthChoice:
    """`sweep` holds (width, development coverage at 80%) pairs. Returns the smallest width that
    reaches the target, else the largest width, flagged as not meeting the target."""
    if not sweep:
        raise ValueError("empty width sweep")
    ordered = sorted(sweep)
    for width, cov in ordered:
        if cov >= target:
            return WidthChoice(width, cov, True)
    width, cov = ordered[-1]
    return WidthChoice(width, cov, False)


def company_bootstrap_coverage(
    result: BacktestResult,
    level: float = 0.8,
    draws: int = 2000,
    seed: int = 0,
    confidence: float = 0.95,
) -> tuple[float, float, float]:
    """(coverage, lower, upper) of the central `level` band. Companies are resampled with
    replacement; every forecast of a drawn company is kept."""
    lo_q, hi_q = (1 - level) / 2, 1 - (1 - level) / 2
    by_ticker: dict[str, list[bool]] = {}
    for r in result.rows:
        by_ticker.setdefault(r.ticker, []).append(lo_q <= r.pit <= hi_q)
    if not by_ticker:
        return float("nan"), float("nan"), float("nan")
    hits = [np.asarray(v, dtype=float) for v in by_ticker.values()]
    point = float(np.concatenate(hits).mean())
    rng = np.random.default_rng(seed)
    n = len(hits)
    stats = np.empty(draws)
    for i in range(draws):
        pick = rng.integers(0, n, n)
        sample = np.concatenate([hits[j] for j in pick])
        stats[i] = sample.mean()
    alpha = (1 - confidence) / 2
    lo, hi = np.quantile(stats, [alpha, 1 - alpha])
    return point, float(lo), float(hi)
