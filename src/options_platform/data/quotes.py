"""One quote-acceptance rule, shared by the market table, the volatility surface and the
risk-neutral density.

A mid price is only used when it comes from a two-sided, uncrossed quote whose spread is at most
MAX_RELATIVE_SPREAD of the mid, and whose mid is not below intrinsic value. A last trade is never
substituted for a mid: stale trades on illiquid strikes are the common case where bid is zero (#4).
Every rejection carries a reason, so callers can count what they dropped.
"""

from __future__ import annotations

import math

# Largest accepted (ask - bid) / mid. Matches the default in analytics/smile.py
# (SmileConfig.max_spread_frac).
MAX_RELATIVE_SPREAD = 0.25
# Smallest mid used for a surface point. Below this, one tick is a large share of the price.
MIN_MID_PRICE = 0.05
# A surface point is kept only when its strike is inside this band times spot (#5).
SURFACE_MONEYNESS_BAND = (0.6, 1.6)
# A solved implied vol outside this range is treated as unidentified and dropped (#5).
SURFACE_IV_RANGE = (0.02, 2.0)
# Smoothing for the per-expiry surface fit. Higher = smoother, less detail. Chosen so the fit
# follows the quotes to about 1 vol point with roughness far below plain interpolation.
SURFACE_SMOOTHING = 1e-3


def _finite(value) -> float | None:
    if value is None:
        return None
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def two_sided_mid(
    bid, ask, max_relative_spread: float = MAX_RELATIVE_SPREAD
) -> tuple[float | None, str | None]:
    """(mid, None) for a usable two-sided quote; (None, reason) otherwise."""
    b, a = _finite(bid), _finite(ask)
    if b is None or a is None:
        return None, "missing bid or ask"
    if b <= 0 or a <= 0:
        return None, "zero bid or ask"
    if b > a:
        return None, "crossed market (bid above ask)"
    mid = (a + b) / 2
    if (a - b) / mid > max_relative_spread:
        return None, f"spread wider than {max_relative_spread:.0%} of mid"
    return mid, None


def _is_call(option_type) -> bool:
    return str(getattr(option_type, "value", option_type)).lower().startswith("call")


def intrinsic_value(spot: float, strike: float, option_type) -> float:
    return max(spot - strike, 0.0) if _is_call(option_type) else max(strike - spot, 0.0)


def checked_mid(
    bid,
    ask,
    spot: float,
    strike: float,
    option_type,
    max_relative_spread: float = MAX_RELATIVE_SPREAD,
) -> tuple[float | None, str | None]:
    """Two-sided mid that is also not below intrinsic value. (mid, None) or (None, reason)."""
    mid, reason = two_sided_mid(bid, ask, max_relative_spread)
    if reason is not None:
        return None, reason
    if mid < intrinsic_value(spot, strike, option_type):
        return None, "mid below intrinsic value"
    return mid, None
