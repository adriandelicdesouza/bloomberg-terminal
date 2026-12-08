"""Finite-difference Greeks for any pricer. Works for American options and as a check on closed
form."""

from __future__ import annotations

from collections.abc import Callable

from options_platform.pricing.bsm import Greeks

# price(spot, t, rate, vol) -> value
PriceFn = Callable[[float, float, float, float], float]

# Smallest vol bump used for vega (issue #19). Below 2 * MIN_VOL_STEP the central down-bump
# would be too close to
# zero to divide by safely, so vega switches to a forward difference with this step.
MIN_VOL_STEP = 1e-5


def fd_greeks(
    price: PriceFn, spot: float, t: float, rate: float, vol: float, bump_t: float = 1 / 365
) -> Greeks:
    """Central-difference Greeks. Theta is per year. Vega is per 1.00 vol. Rho is per 1.00 rate.

    Works for 0 < vol < 0.0005 (issue #19): vega uses a forward difference with step MIN_VOL_STEP
    when vol is below 2 * MIN_VOL_STEP, so the vol bump never divides by a near-zero step or steps
    to a non-positive vol.
    For vol >= 2 * MIN_VOL_STEP the central difference is unchanged.
    """
    if t <= 0:
        raise ValueError("time to expiry must be positive")
    if vol <= 0:
        raise ValueError("vol must be positive")
    bump_t = min(
        bump_t, t / 4
    )  # short expiries: shrink the theta bump so it never exceeds time left
    h_s = spot * 0.001
    h_v = min(0.0005, vol / 2)  # the down-bump stays positive while h_v <= vol / 2
    h_r = 0.0005

    p_up = price(spot + h_s, t, rate, vol)
    p_dn = price(spot - h_s, t, rate, vol)
    p_mid = price(spot, t, rate, vol)

    delta = (p_up - p_dn) / (2 * h_s)
    gamma = (p_up - 2 * p_mid + p_dn) / (h_s**2)
    if h_v >= MIN_VOL_STEP:
        vega = (price(spot, t, rate, vol + h_v) - price(spot, t, rate, vol - h_v)) / (2 * h_v)
    else:
        vega = (price(spot, t, rate, vol + MIN_VOL_STEP) - p_mid) / MIN_VOL_STEP
    rho = (price(spot, t, rate + h_r, vol) - price(spot, t, rate - h_r, vol)) / (2 * h_r)
    theta = -(price(spot, t + bump_t, rate, vol) - price(spot, t - bump_t, rate, vol)) / (
        2 * bump_t
    )

    return Greeks(delta=delta, gamma=gamma, theta=theta, vega=vega, rho=rho)
