"""Implied share price from the option density, checked against lognormal known answers."""

import math
from datetime import datetime

import pytest
from scipy.stats import norm

from options_platform.analytics.implied_price import implied_price, render_implied_price
from options_platform.analytics.smile import SmileConfig, analyse, build_chain
from options_platform.domain import OptionType
from options_platform.pricing.bsm import bsm_price

QUOTE = "2026-11-13T10:00:00"
EXPIRY = "2026-12-24T16:00:00"
SPOT, RATE, DIV, VOL = 100.0, 0.04, 0.0, 0.25
WIDE = [60 + 2.5 * i for i in range(33)]  # 60 to 140


def _years():
    delta = datetime.fromisoformat(EXPIRY) - datetime.fromisoformat(QUOTE)
    return delta.total_seconds() / (365 * 24 * 3600)


def _result(strikes):
    t = _years()
    rows = []
    for k in strikes:
        c = bsm_price(SPOT, k, t, RATE, VOL, OptionType.CALL, DIV)
        p = bsm_price(SPOT, k, t, RATE, VOL, OptionType.PUT, DIV)
        rows.append(dict(strike=k, call_bid=c, call_ask=c, put_bid=p, put_ask=p))
    chain = build_chain(
        rows,
        quote_date=QUOTE,
        expiry=EXPIRY,
        spot=SPOT,
        risk_free_rate=RATE,
        dividend_yield=DIV,
    )
    return analyse(chain, SmileConfig(density=True))


@pytest.fixture(scope="module")
def flat():
    return implied_price(_result(WIDE))


def test_mean_is_the_forward(flat):
    assert flat.mean == pytest.approx(flat.forward, rel=0.005)


def test_median_matches_lognormal(flat):
    t = _years()
    forward = SPOT * math.exp(RATE * t)
    expected = forward * math.exp(-0.5 * VOL**2 * t)
    assert flat.median == pytest.approx(expected, abs=0.5)


def test_chance_above_spot_matches_lognormal(flat):
    t = _years()
    expected = norm.cdf((RATE - DIV - 0.5 * VOL**2) * t / (VOL * t**0.5))
    assert flat.prob_above_spot == pytest.approx(expected, abs=0.01)


def test_density_integrates_to_one(flat):
    assert flat.coverage == pytest.approx(1.0, abs=0.02)


def test_percentiles_increase(flat):
    values = list(flat.percentiles.values())
    assert values == sorted(values)


def test_spot_outside_quoted_strikes_has_no_probability():
    result = _result([110 + 2.5 * i for i in range(13)])
    ip = implied_price(result)
    assert ip is not None
    assert any("outside the quoted strikes" in note for note in ip.notes)


def test_no_density_returns_none():
    assert implied_price(_result([95, 100])) is None


def test_render_mentions_median(flat):
    assert "median" in render_implied_price(flat)


def test_fitted_density_is_continuous_on_a_sparse_chain():
    from options_platform.analytics.smile_density import fitted_density

    sparse = [60, 65, 70, 75, 80, 90, 100, 110, 120]
    fd = fitted_density(_result(sparse))
    assert fd is not None
    assert min(fd.density) >= 0
    assert fd.negative_share < 0.01
    assert fd.strikes[0] < 60 and fd.strikes[-1] > 120  # wings extend past the quotes
    assert fd.wing_mass == pytest.approx(1 - fd.quoted_mass)


def test_fitted_density_uses_fitted_method(flat):
    assert flat.method == "fitted smile"


def test_thin_fit_is_flagged():
    ip = implied_price(_result([95, 100, 105, 110]))
    assert ip is not None
    assert any("usable strikes" in note for note in ip.notes)
