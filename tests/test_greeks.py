import pytest

from options_platform.domain import ExerciseStyle, OptionType
from options_platform.pricing.binomial import crr_price
from options_platform.pricing.bsm import bsm_greeks, bsm_price
from options_platform.pricing.greeks import fd_greeks

CALL = OptionType.CALL
PUT = OptionType.PUT


@pytest.mark.parametrize("option_type", [CALL, PUT])
def test_fd_greeks_match_closed_form_bsm(option_type):
    s, k, t, r, v, q = 100.0, 105.0, 0.5, 0.03, 0.3, 0.01
    closed = bsm_greeks(s, k, t, r, v, option_type, q)
    fd = fd_greeks(lambda s_, t_, r_, v_: bsm_price(s_, k, t_, r_, v_, option_type, q), s, t, r, v)
    assert fd.delta == pytest.approx(closed.delta, abs=1e-4)
    assert fd.gamma == pytest.approx(closed.gamma, abs=1e-4)
    assert fd.vega == pytest.approx(closed.vega, abs=1e-3)
    assert fd.rho == pytest.approx(closed.rho, abs=1e-3)
    assert fd.theta == pytest.approx(closed.theta, abs=1e-3)


def test_fd_greeks_american_put_sign():
    g = fd_greeks(lambda s_, t_, r_, v_: crr_price(s_, 100, t_, r_, v_, PUT, ExerciseStyle.AMERICAN, steps=200), 95, 1.0, 0.05, 0.25)
    assert -1 < g.delta < 0
    assert g.gamma > 0
    assert g.vega > 0

@pytest.mark.parametrize("vol", [1e-4, 1e-3])
def test_fd_greeks_finite_for_tiny_positive_vol(vol):
    # Issue #19: the old fixed 0.0005 bump made the down-bump non-positive and raised.
    closed = bsm_greeks(100, 100, 0.5, 0.03, vol, CALL)
    fd = fd_greeks(lambda s_, t_, r_, v_: bsm_price(s_, 100, t_, r_, v_, CALL), 100, 0.5, 0.03, vol)
    assert fd.vega == pytest.approx(closed.vega, abs=1e-2)
    assert fd.delta == pytest.approx(closed.delta, abs=1e-4)
