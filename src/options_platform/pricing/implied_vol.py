"""Implied volatility by root finding on any pricer that is increasing in vol."""

from __future__ import annotations

from collections.abc import Callable

from scipy.optimize import brentq

from options_platform.domain import OptionType
from options_platform.pricing.bsm import bsm_price

# price_at_vol(vol) -> model value
PriceAtVol = Callable[[float], float]

# A solved vol is only meaningful if the price actually responds to vol. Below this vega
# (price change per 1.00 of vol, so a 1-vol-point move changes price by under 1e-6) no
# quote tick can identify a vol, and the root is numerical noise. Measured on a BSM grid:
# correct solves have vega around 1 or more; the silent failures have vega below 1e-8.
MIN_VEGA = 1e-4
# Maximum |model price - market price| accepted at the returned root.
MAX_RESIDUAL = 1e-8


def solve_implied_vol(
    market_price: float,
    price_at_vol: PriceAtVol,
    low: float = 1e-4,
    high: float = 5.0,
) -> float:
    """Find vol where price_at_vol(vol) equals market_price.

    Raises ValueError when no root exists in bounds, or when the root is not identified:
    the price is too insensitive to vol (|vega| < MIN_VEGA) or the model price at the
    root misses the market price by more than MAX_RESIDUAL. Callers treat the error as
    "no implied vol" rather than receiving a spurious value.
    """
    if market_price <= 0:
        raise ValueError("market price must be positive")
    f_low = price_at_vol(low) - market_price
    f_high = price_at_vol(high) - market_price
    if f_low > 0:
        raise ValueError("market price below model value at minimum vol (check intrinsic/bid-ask)")
    if f_high < 0:
        raise ValueError("market price above model value at maximum vol")
    root = float(brentq(lambda v: price_at_vol(v) - market_price, low, high, xtol=1e-10))

    residual = price_at_vol(root) - market_price
    if abs(residual) > MAX_RESIDUAL:
        raise ValueError("no vol reproduces the market price (residual too large)")
    h = max(1e-6, 1e-4 * root)
    vega = (price_at_vol(root + h) - price_at_vol(max(root - h, low))) / (
        root + h - max(root - h, low)
    )
    if abs(vega) < MIN_VEGA:
        raise ValueError(
            "price is insensitive to vol here (vega near zero), so vol is not identified"
        )
    return root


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
