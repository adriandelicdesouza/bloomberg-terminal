import math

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
    g = fd_greeks(
        lambda s_, t_, r_, v_: crr_price(
            s_, 100, t_, r_, v_, PUT, ExerciseStyle.AMERICAN, steps=200
        ),
        95,
        1.0,
        0.05,
        0.25,
    )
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


@pytest.mark.parametrize("option_type", [CALL, PUT])
@pytest.mark.parametrize("vol", [1e-7, 1e-6, 1e-5, 1.5e-5, 2e-5, 1e-4, 2e-4, 4.9e-4])
def test_fd_greeks_finite_and_positive_vol_across_0_to_0005(option_type, vol):
    # Issue #19 acceptance: for 0 < vol < 0.0005 every Greek is finite, no price call gets a
    # non-positive vol, and
    # the values agree with the closed form. Vega is near zero here, so the comparison is absolute.
    seen_vols = []

    def price(s_, t_, r_, v_):
        seen_vols.append(v_)
        return bsm_price(s_, 100, t_, r_, v_, option_type)

    fd = fd_greeks(price, 100, 0.5, 0.03, vol)
    closed = bsm_greeks(100, 100, 0.5, 0.03, vol, option_type)
    assert min(seen_vols) > 0
    for value in (fd.delta, fd.gamma, fd.theta, fd.vega, fd.rho):
        assert math.isfinite(value)
    assert fd.delta == pytest.approx(closed.delta, abs=1e-3)
    assert fd.vega == pytest.approx(closed.vega, abs=1e-2)


@pytest.mark.parametrize("vol", [2e-5, 1e-4, 4.9e-4])
def test_fd_greeks_vega_matches_forward_difference_reference_at_low_vol(vol):
    # The vega step is MIN_VOL_STEP (1e-5) when vol < 2e-5 and the central step min(0.0005, vol/2)
    # otherwise. Checked directly against a hand-written reference of the same scheme so the step
    # rule is pinned.
    def price(s_, t_, r_, v_):
        return bsm_price(s_, 100, t_, r_, v_, CALL)

    h = min(0.0005, vol / 2)
    expected = (price(100, 0.5, 0.03, vol + h) - price(100, 0.5, 0.03, vol - h)) / (2 * h)
    assert fd_greeks(price, 100, 0.5, 0.03, vol).vega == pytest.approx(
        expected, rel=1e-9, abs=1e-12
    )


def test_fd_greeks_vega_below_threshold_uses_forward_step():
    # Below 2 * MIN_VOL_STEP the central down-bump would be too close to zero, so vega is a forward
    # difference
    # with step MIN_VOL_STEP and never evaluates a vol at or below zero.
    from options_platform.pricing.greeks import MIN_VOL_STEP

    vol = 1e-6

    def price(s_, t_, r_, v_):
        return bsm_price(s_, 100, t_, r_, v_, CALL)

    expected = (
        price(100, 0.5, 0.03, vol + MIN_VOL_STEP) - price(100, 0.5, 0.03, vol)
    ) / MIN_VOL_STEP
    assert fd_greeks(price, 100, 0.5, 0.03, vol).vega == pytest.approx(
        expected, rel=1e-9, abs=1e-12
    )


def test_fd_greeks_rejects_non_positive_vol():
    with pytest.raises(ValueError):
        fd_greeks(lambda s_, t_, r_, v_: bsm_price(s_, 100, t_, r_, v_, CALL), 100, 0.5, 0.03, 0.0)
