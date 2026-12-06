import math

import pytest

from options_platform.domain import OptionType
from options_platform.pricing.bsm import bsm_greeks, bsm_price

CALL = OptionType.CALL
PUT = OptionType.PUT


def test_hull_reference_prices():
    # Hull, Options Futures and Other Derivatives: S=42, K=40, r=10%, sigma=20%, T=0.5, no dividend
    assert bsm_price(42, 40, 0.5, 0.10, 0.20, CALL) == pytest.approx(4.76, abs=0.01)
    assert bsm_price(42, 40, 0.5, 0.10, 0.20, PUT) == pytest.approx(0.81, abs=0.01)


def test_put_call_parity_with_dividend():
    s, k, t, r, v, q = 100.0, 95.0, 0.75, 0.04, 0.25, 0.02
    c = bsm_price(s, k, t, r, v, CALL, q)
    p = bsm_price(s, k, t, r, v, PUT, q)
    assert c - p == pytest.approx(s * math.exp(-q * t) - k * math.exp(-r * t), abs=1e-10)


def test_expiry_returns_intrinsic():
    assert bsm_price(110, 100, 0, 0.05, 0.2, CALL) == pytest.approx(10)
    assert bsm_price(110, 100, 0, 0.05, 0.2, PUT) == pytest.approx(0)


@pytest.mark.parametrize("option_type", [CALL, PUT])
def test_greeks_match_finite_difference(option_type):
    s, k, t, r, v, q = 100.0, 105.0, 0.5, 0.03, 0.3, 0.01
    g = bsm_greeks(s, k, t, r, v, option_type, q)
    h_s, h_v, h_t, h_r = 0.01, 1e-5, 1e-5, 1e-6

    def price(**kw):
        args = dict(spot=s, strike=k, t=t, rate=r, vol=v, option_type=option_type, q=q)
        args.update(kw)
        return bsm_price(**args)

    delta_fd = (price(spot=s + h_s) - price(spot=s - h_s)) / (2 * h_s)
    gamma_fd = (price(spot=s + h_s) - 2 * price() + price(spot=s - h_s)) / h_s**2
    vega_fd = (price(vol=v + h_v) - price(vol=v - h_v)) / (2 * h_v)
    rho_fd = (price(rate=r + h_r) - price(rate=r - h_r)) / (2 * h_r)
    theta_fd = -(price(t=t + h_t) - price(t=t - h_t)) / (2 * h_t)

    assert g.delta == pytest.approx(delta_fd, abs=1e-5)
    assert g.gamma == pytest.approx(gamma_fd, abs=1e-4)
    assert g.vega == pytest.approx(vega_fd, abs=1e-4)
    assert g.rho == pytest.approx(rho_fd, abs=1e-4)
    assert g.theta == pytest.approx(theta_fd, abs=1e-4)


def test_invalid_inputs_raise():
    with pytest.raises(ValueError):
        bsm_price(-1, 100, 1, 0.05, 0.2, CALL)
    with pytest.raises(ValueError):
        bsm_price(100, 100, 1, 0.05, 0, CALL)
    with pytest.raises(ValueError):
        bsm_greeks(100, 100, 0, 0.05, 0.2, CALL)
