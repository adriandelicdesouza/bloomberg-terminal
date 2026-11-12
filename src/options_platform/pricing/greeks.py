"""Finite-difference Greeks for any pricer. Works for American options and as a check on closed form."""

from __future__ import annotations

from collections.abc import Callable

from options_platform.pricing.bsm import Greeks

# price(spot, t, rate, vol) -> value
PriceFn = Callable[[float, float, float, float], float]


def fd_greeks(price: PriceFn, spot: float, t: float, rate: float, vol: float, bump_t: float = 1 / 365) -> Greeks:
    """Central-difference Greeks. Theta is per year. Vega is per 1.00 vol. Rho is per 1.00 rate."""
    if t <= 0:
        raise ValueError("time to expiry must be positive")
    bump_t = min(bump_t, t / 4)  # short expiries: shrink the theta bump so it never exceeds time left
    h_s = spot * 0.001
    # Bump is capped at half the vol so the down-bump stays positive for very small vols.
    h_v = min(0.0005, vol / 2)
    h_r = 0.0005

    p_up = price(spot + h_s, t, rate, vol)
    p_dn = price(spot - h_s, t, rate, vol)
    p_mid = price(spot, t, rate, vol)

    delta = (p_up - p_dn) / (2 * h_s)
    gamma = (p_up - 2 * p_mid + p_dn) / (h_s**2)
    vega = (price(spot, t, rate, vol + h_v) - price(spot, t, rate, vol - h_v)) / (2 * h_v)
    rho = (price(spot, t, rate + h_r, vol) - price(spot, t, rate - h_r, vol)) / (2 * h_r)
    theta = -(price(spot, t + bump_t, rate, vol) - price(spot, t - bump_t, rate, vol)) / (2 * bump_t)

    return Greeks(delta=delta, gamma=gamma, theta=theta, vega=vega, rho=rho)