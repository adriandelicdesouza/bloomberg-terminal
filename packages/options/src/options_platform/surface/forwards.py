"""Per-expiry forward, implied dividend and implied borrow from put-call parity (#106, D19a.4).

For each expiry, put-call parity on strike pairs gives C - P = DF * (F - K). A straight line of
(C - P) against K therefore has slope -DF and intercept DF * F. The line is fitted with the
Theil-Sen estimator (a median of pairwise slopes), so one bad quote does not move the forward.
Only the strikes nearest the money are used.

Outputs are floats, labelled as analytics output (the spec allows floats for surface fits).
Nothing here is stored as an authoritative price.

Derived carry:
- ``implied_rate`` is -ln(DF) / T, the rate the parity prices imply.
- ``implied_dividend_pv`` is S - F * exp(-r T): the dividend PV the forward implies if borrow is
  zero.
- ``borrow`` is the carry left after the rate and the scheduled dividends, annualised:
  r - ln(F / (S - PV_scheduled)) / T. A positive value is a borrow cost (or an unscheduled
  dividend). Hard-to-borrow is a flag on this proxy, not a borrow-fee feed.
- ``gap_flag`` is set when the implied dividend PV and the scheduled PV differ by more than
  ``DIVIDEND_GAP_TOLERANCE`` times spot.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from scipy.stats import theilslopes

# Strike pairs used per expiry, the nearest to spot in log-moneyness.
NEAR_ATM_PAIRS = 7
# A parity line needs at least this many strikes to be a fit at all.
MIN_PARITY_PAIRS = 3
# Gap between implied and scheduled dividend PV, as a fraction of spot, that is flagged.
DIVIDEND_GAP_TOLERANCE = 0.01
# Implied borrow (annualised) above which the name is flagged hard to borrow (proxy).
HARD_TO_BORROW_THRESHOLD = 0.05


@dataclass(frozen=True)
class ForwardFit:
    expiry_years: float
    forward: float
    discount_factor: float
    implied_rate: float
    strikes_used: tuple[float, ...]
    residual: float  # largest absolute parity residual over the strikes used, in price units
    implied_dividend_pv: float
    scheduled_dividend_pv: float
    dividend_gap: float  # implied minus scheduled dividend PV, price units
    borrow: float  # annualised carry left after rates and scheduled dividends
    gap_flag: bool
    hard_to_borrow: bool


def _nearest_pairs(
    spot: float, pairs: Sequence[tuple[float, float, float]], n: int
) -> list[tuple[float, float, float]]:
    ranked = sorted(pairs, key=lambda p: abs(math.log(p[0] / spot)))
    return sorted(ranked[:n], key=lambda p: p[0])


def fit_forward(
    spot: float,
    expiry_years: float,
    rate: float,
    pairs: Sequence[tuple[float, float, float]],
    *,
    scheduled_dividend_pv: float = 0.0,
    n_pairs: int = NEAR_ATM_PAIRS,
) -> ForwardFit:
    """Forward for one expiry from ``(strike, call_mid, put_mid)`` triples.

    ``rate`` is the continuous curve rate to expiry. ``scheduled_dividend_pv`` is the PV of the
    dividends in the discrete schedule that fall before expiry (see ``options_platform.dividends``).
    Raises ``ValueError`` on bad input or when there are too few usable pairs.
    """
    if spot <= 0 or expiry_years <= 0:
        raise ValueError("spot and expiry must be positive")
    for strike, call, put in pairs:
        if strike <= 0 or not (math.isfinite(call) and math.isfinite(put)):
            raise ValueError("strikes must be positive and mids finite")
    usable = [p for p in pairs if p[1] > 0 and p[2] > 0]
    if len(usable) < MIN_PARITY_PAIRS:
        raise ValueError(f"need at least {MIN_PARITY_PAIRS} strike pairs with two-sided prices")
    chosen = _nearest_pairs(spot, usable, n_pairs)
    if len({p[0] for p in chosen}) < 2:
        raise ValueError("parity needs at least two distinct strikes")

    strikes = np.array([p[0] for p in chosen], dtype=float)
    diffs = np.array([p[1] - p[2] for p in chosen], dtype=float)
    slope, _intercept, _lo, _hi = theilslopes(diffs, strikes)
    # Median of residuals, not scipy's median(y) - slope * median(x). One bad quote must not
    # move it.
    intercept = float(np.median(diffs - slope * strikes))
    discount_factor = -float(slope)
    if not (0.0 < discount_factor <= 1.5):
        raise ValueError("parity slope does not give a sensible discount factor")
    forward = intercept / discount_factor
    if forward <= 0:
        raise ValueError("parity gives a non-positive forward")

    residual = float(np.max(np.abs(diffs - (intercept + slope * strikes))))
    implied_rate = -math.log(discount_factor) / expiry_years
    implied_dividend_pv = spot - forward * math.exp(-rate * expiry_years)
    remaining = spot - scheduled_dividend_pv
    if remaining <= 0:
        raise ValueError("scheduled dividends exceed spot")
    borrow = rate - math.log(forward / remaining) / expiry_years
    dividend_gap = implied_dividend_pv - scheduled_dividend_pv
    return ForwardFit(
        expiry_years=expiry_years,
        forward=forward,
        discount_factor=discount_factor,
        implied_rate=implied_rate,
        strikes_used=tuple(float(k) for k in strikes),
        residual=residual,
        implied_dividend_pv=implied_dividend_pv,
        scheduled_dividend_pv=scheduled_dividend_pv,
        dividend_gap=dividend_gap,
        borrow=borrow,
        gap_flag=abs(dividend_gap) > DIVIDEND_GAP_TOLERANCE * spot,
        hard_to_borrow=borrow > HARD_TO_BORROW_THRESHOLD,
    )
