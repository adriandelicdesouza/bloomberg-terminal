"""One quote-acceptance rule, shared by the market table, the volatility surface and the
risk-neutral density.

A mid price is only used when it comes from a two-sided, uncrossed quote whose spread is at most
MAX_RELATIVE_SPREAD of the mid, and whose mid is not below intrinsic value. A last trade is never
substituted for a mid: stale trades on illiquid strikes are the common case where bid is zero (#4).
Every rejection carries a reason, so callers can count what they dropped.
"""

from __future__ import annotations

import math

# Largest accepted (ask - bid) / mid. The one spread limit (D34); every caller uses it.
MAX_RELATIVE_SPREAD = 0.25
# Smallest mid used for a surface point. Below this, one tick is a large share of the price.
MIN_MID_PRICE = 0.05
# A surface point is kept only when its strike is inside this band times spot (#5).
SURFACE_MONEYNESS_BAND = (0.6, 1.6)
# A solved implied vol outside this range is treated as unidentified and dropped (#5).
SURFACE_IV_RANGE = (0.02, 2.0)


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


def european_lower_bound(
    spot: float, strike: float, option_type, rate: float, div_yield: float, t_years: float
) -> float:
    """No-arbitrage lower bound for a European option: the discounted intrinsic value."""
    df_r, df_q = math.exp(-rate * t_years), math.exp(-div_yield * t_years)
    if _is_call(option_type):
        return max(spot * df_q - strike * df_r, 0.0)
    return max(strike * df_r - spot * df_q, 0.0)


def checked_mid(
    bid,
    ask,
    spot: float,
    strike: float,
    option_type,
    max_relative_spread: float = MAX_RELATIVE_SPREAD,
    *,
    exercise: str = "american",
    rate: float = 0.0,
    div_yield: float = 0.0,
    t_years: float | None = None,
) -> tuple[float | None, str | None]:
    """Two-sided mid that is also not below its lower bound. (mid, None) or (None, reason).

    exercise="american" (default) checks against undiscounted intrinsic value, the correct
    lower bound for US listed options. exercise="european" checks against the discounted
    bound and needs rate, div_yield and t_years (years to expiry).
    """
    mid, reason = two_sided_mid(bid, ask, max_relative_spread)
    if reason is not None:
        return None, reason
    if exercise == "american":
        bound = intrinsic_value(spot, strike, option_type)
    elif exercise == "european":
        if t_years is None:
            raise ValueError("exercise='european' needs t_years")
        bound = european_lower_bound(spot, strike, option_type, rate, div_yield, t_years)
    else:
        raise ValueError(f"unknown exercise style: {exercise!r}")
    if mid < bound:
        return None, "mid below intrinsic value" if exercise == "american" else (
            "mid below European lower bound"
        )
    return mid, None
