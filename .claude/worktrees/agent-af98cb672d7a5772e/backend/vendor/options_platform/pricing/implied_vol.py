"""Implied volatility by root finding on any pricer that is increasing in vol."""

from __future__ import annotations

from collections.abc import Callable

from scipy.optimize import brentq

from options_platform.domain import OptionType
from options_platform.pricing.bsm import bsm_price

# price_at_vol(vol) -> model value
PriceAtVol = Callable[[float], float]


def solve_implied_vol(
    market_price: float,
    price_at_vol: PriceAtVol,
    low: float = 1e-4,
    high: float = 5.0,
) -> float:
    """Find vol where price_at_vol(vol) equals market_price. Raises ValueError if no root in bounds."""
    if market_price <= 0:
        raise ValueError("market price must be positive")
    f_low = price_at_vol(low) - market_price
    f_high = price_at_vol(high) - market_price
    if f_low > 0:
        raise ValueError("market price below model value at minimum vol (check intrinsic/bid-ask)")
    if f_high < 0:
        raise ValueError("market price above model value at maximum vol")
    return float(brentq(lambda v: price_at_vol(v) - market_price, low, high, xtol=1e-10))


def bsm_implied_vol(
    market_price: float,
    spot: float,
    strike: float,
    t: float,
    rate: float,
    option_type: OptionType,
    q: float = 0.0,
) -> float:
    return solve_implied_vol(
        market_price,
        lambda v: bsm_price(spot, strike, t, rate, v, option_type, q),
    )