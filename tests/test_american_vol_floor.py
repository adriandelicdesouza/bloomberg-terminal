"""American CRR pricing at very low vol: a documented floor and a flag, not a ValueError.

Issue #34. Also covers issue #19: fd_greeks on an American tree at tiny vol stays finite.
"""

import math

import pytest

from options_platform.domain import ExerciseStyle, OptionType
from options_platform.pricing.binomial import (
    AMERICAN_VOL_FLOOR,
    crr_price,
    crr_price_detail,
    tree_vol,
)
from options_platform.pricing.greeks import fd_greeks

CALL = OptionType.CALL
PUT = OptionType.PUT
AM = ExerciseStyle.AMERICAN
EU = ExerciseStyle.EUROPEAN


@pytest.mark.parametrize("option_type", [CALL, PUT])
@pytest.mark.parametrize("vol", [1e-6, 1e-4, 5e-4, 1e-3])
def test_american_low_vol_does_not_raise_and_is_floored(option_type, vol):
    detail = crr_price_detail(100, 100, 1.0, 0.04, vol, option_type, AM, steps=1001)
    assert math.isfinite(detail.price)
    assert detail.floored is True
    assert detail.vol_used == AMERICAN_VOL_FLOOR
    # The floored price is the price at the floor vol, exactly.
    at_floor = crr_price(100, 100, 1.0, 0.04, AMERICAN_VOL_FLOOR, option_type, AM, steps=1001)
    assert detail.price == at_floor


def test_floor_is_documented_as_one_percent():
    assert AMERICAN_VOL_FLOOR == 0.01


def test_valid_inputs_are_not_floored_and_keep_their_price():
    # A request the tree already handles keeps its own vol and its price (no change for valid
    # inputs).
    detail = crr_price_detail(100, 90, 1.0, 0.05, 0.3, CALL, AM, q=0.0, steps=400)
    assert detail.floored is False
    assert detail.vol_used == 0.3
    assert detail.price == crr_price(100, 90, 1.0, 0.05, 0.3, CALL, AM, q=0.0, steps=400)


def test_tree_vol_reports_the_floor_only_when_the_tree_needs_it():
    assert tree_vol(1.0, 0.04, 0.0, 0.3, 1001) == (0.3, False)
    vol_used, floored = tree_vol(1.0, 0.04, 0.0, 1e-4, 1001)
    assert floored is True and vol_used == AMERICAN_VOL_FLOOR


def test_rate_based_minimum_applies_when_it_exceeds_the_floor():
    # With rate 50% and 20 steps, the probability needs vol above about 0.11, which is larger than
    # the 1% floor. The tree must still run, at the rate-based minimum.
    vol_used, floored = tree_vol(1.0, 0.5, 0.0, 0.05, 20)
    assert floored is True
    assert vol_used > AMERICAN_VOL_FLOOR
    price = crr_price(100, 100, 1.0, 0.5, 0.05, PUT, AM, steps=20)
    assert math.isfinite(price)


def test_european_tree_at_low_vol_is_floored_too():
    detail = crr_price_detail(100, 100, 1.0, 0.04, 1e-5, CALL, EU, steps=500)
    assert detail.floored is True and math.isfinite(detail.price)


@pytest.mark.parametrize("option_type", [CALL, PUT])
def test_american_fd_greeks_stay_finite_at_tiny_vol(option_type):
    # Issue #19 with the American tree: the Greeks are finite at tiny vol.
    g = fd_greeks(
        lambda s, t, r, v: crr_price(s, 100, t, r, v, option_type, AM, steps=300),
        100,
        1.0,
        0.04,
        1e-4,
    )
    for value in (g.delta, g.gamma, g.theta, g.vega, g.rho):
        assert math.isfinite(value)


def test_price_endpoint_american_low_vol_returns_a_flagged_price_not_an_error():
    from options_platform.web.app import PriceRequest, price

    body = price(
        PriceRequest(
            spot=100, strike=100, t=1.0, rate=0.04, vol=1e-4, option_type="put", exercise="american"
        )
    )
    assert math.isfinite(body["price"])
    assert body["tree_vol_floored"] is True
    assert body["tree_vol_used"] == AMERICAN_VOL_FLOOR
    assert any(note["title"] == "Vol floored" for note in body["explanations"])


def test_non_positive_vol_is_still_rejected():
    with pytest.raises(ValueError, match="positive"):
        crr_price(100, 100, 1.0, 0.04, 0.0, CALL, AM)
