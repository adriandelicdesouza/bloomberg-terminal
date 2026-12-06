"""Black-Scholes-Merton pricing and Greeks for European options (continuous dividend yield q).

Conventions:
- t is time to expiry in years.
- rate and q are continuous annual rates.
- vol is annualised volatility.
- vega is per 1.00 change in vol; rho is per 1.00 change in rate; theta is per year.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from scipy.stats import norm

from options_platform.domain import OptionType


@dataclass(frozen=True)
class Greeks:
    delta: float
    gamma: float
    theta: float
    vega: float
    rho: float


def _validate(spot: float, strike: float, vol: float) -> None:
    if spot <= 0 or strike <= 0:
        raise ValueError("spot and strike must be positive")
    if vol <= 0:
        raise ValueError("vol must be positive")


def _d1_d2(
    spot: float, strike: float, t: float, rate: float, vol: float, q: float
) -> tuple[float, float]:
    vol_sqrt_t = vol * math.sqrt(t)
    d1 = (math.log(spot / strike) + (rate - q + 0.5 * vol * vol) * t) / vol_sqrt_t
    return d1, d1 - vol_sqrt_t


def _intrinsic(spot: float, strike: float, option_type: OptionType) -> float:
    if option_type is OptionType.CALL:
        return max(spot - strike, 0.0)
    return max(strike - spot, 0.0)


def bsm_price(
    spot: float,
    strike: float,
    t: float,
    rate: float,
    vol: float,
    option_type: OptionType,
    q: float = 0.0,
) -> float:
    """European option price. At or past expiry returns intrinsic value."""
    _validate(spot, strike, vol)
    if t <= 0:
        return _intrinsic(spot, strike, option_type)
    d1, d2 = _d1_d2(spot, strike, t, rate, vol, q)
    disc_r = math.exp(-rate * t)
    disc_q = math.exp(-q * t)
    if option_type is OptionType.CALL:
        return spot * disc_q * norm.cdf(d1) - strike * disc_r * norm.cdf(d2)
    return strike * disc_r * norm.cdf(-d2) - spot * disc_q * norm.cdf(-d1)


def bsm_greeks(
    spot: float,
    strike: float,
    t: float,
    rate: float,
    vol: float,
    option_type: OptionType,
    q: float = 0.0,
) -> Greeks:
    """Closed-form European Greeks. Requires t > 0."""
    _validate(spot, strike, vol)
    if t <= 0:
        raise ValueError("Greeks need time to expiry > 0")
    d1, d2 = _d1_d2(spot, strike, t, rate, vol, q)
    disc_r = math.exp(-rate * t)
    disc_q = math.exp(-q * t)
    pdf_d1 = norm.pdf(d1)
    sqrt_t = math.sqrt(t)

    gamma = disc_q * pdf_d1 / (spot * vol * sqrt_t)
    vega = spot * disc_q * pdf_d1 * sqrt_t

    if option_type is OptionType.CALL:
        delta = disc_q * norm.cdf(d1)
        theta = (
            -spot * disc_q * pdf_d1 * vol / (2 * sqrt_t)
            - rate * strike * disc_r * norm.cdf(d2)
            + q * spot * disc_q * norm.cdf(d1)
        )
        rho = strike * t * disc_r * norm.cdf(d2)
    else:
        delta = -disc_q * norm.cdf(-d1)
        theta = (
            -spot * disc_q * pdf_d1 * vol / (2 * sqrt_t)
            + rate * strike * disc_r * norm.cdf(-d2)
            - q * spot * disc_q * norm.cdf(-d1)
        )
        rho = -strike * t * disc_r * norm.cdf(-d2)

    return Greeks(delta=delta, gamma=gamma, theta=theta, vega=vega, rho=rho)
