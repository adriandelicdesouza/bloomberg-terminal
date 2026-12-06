"""Golden values for the option-implied density, checked against closed forms (assessment #7).

Every expected number here comes from a closed-form lognormal or from the Black-Scholes formula, not
from the code under test.
"""

import math

import numpy as np
import pytest
from scipy.stats import lognorm, norm

from nd_geometry.option_combine import (
    _bsm_call,
    implied_vol_call,
    option_density,
    otm_call_quotes,
)

S, R, T, VOL = 100.0, 0.04, 0.5, 0.22
FORWARD = S * math.exp(R * T)
MU = (
    math.log(FORWARD) - 0.5 * VOL * VOL * T
)  # lognormal log-mean of S_T under the risk-neutral measure
SD = VOL * math.sqrt(T)
STRIKES = np.arange(60.0, 151.0, 5.0)


def _flat_chain(rate=R, t=T, spot=S, vol=VOL, q=0.0):
    quotes = []
    for k in STRIKES:
        call = _bsm_call(spot, float(k), t, rate, vol, q)
        if k >= spot:
            quotes.append((float(k), "call", call))
        else:
            quotes.append(
                (float(k), "put", call - spot * math.exp(-q * t) + k * math.exp(-rate * t))
            )
    return otm_call_quotes(quotes, spot, rate, t, q)


def test_flat_vol_tail_probabilities_match_the_lognormal():
    strikes, calls = _flat_chain()
    opt = option_density(strikes, calls, S, R, T)
    for level in (80.0, 100.0, 125.0):
        assert opt.prob_above(level) == pytest.approx(
            lognorm.sf(level, SD, scale=math.exp(MU)), abs=2e-3
        )


def test_flat_vol_mass_outside_the_quotes_matches_the_lognormal_tails():
    strikes, calls = _flat_chain()
    opt = option_density(strikes, calls, S, R, T)
    assert opt.mass_below_quotes == pytest.approx(
        lognorm.cdf(60.0, SD, scale=math.exp(MU)), abs=2e-3
    )
    assert opt.mass_above_quotes == pytest.approx(
        lognorm.sf(150.0, SD, scale=math.exp(MU)), abs=2e-3
    )


def test_flat_vol_density_mean_is_the_forward():
    strikes, calls = _flat_chain()
    opt = option_density(strikes, calls, S, R, T)
    assert opt.mean() == pytest.approx(FORWARD, rel=1e-4)
    assert opt.fit_rmse_vol < 1e-6
    assert opt.points == len(STRIKES)


def test_put_quotes_convert_to_the_call_price_at_the_same_vol():
    # Put-call parity with a dividend yield: the converted put must equal the call at the same vol.
    q = 0.03
    strikes, calls = _flat_chain(q=q)
    for k, c in zip(strikes, calls, strict=True):
        assert c == pytest.approx(_bsm_call(S, k, T, R, VOL, q), abs=1e-9)


def test_implied_vol_round_trip_and_no_arbitrage_bounds():
    price = _bsm_call(S, 110.0, T, R, VOL, 0.0)
    assert implied_vol_call(price, S, 110.0, T, R, 0.0) == pytest.approx(VOL, abs=1e-8)
    # Below intrinsic and above spot are outside the no-arbitrage bounds: no answer, not a number.
    assert implied_vol_call(0.5 * (S - 110.0 * math.exp(-R * T)), S, 110.0, T, R, 0.0) is None
    assert implied_vol_call(S + 1.0, S, 110.0, T, R, 0.0) is None


def test_lognormal_quantiles_match_closed_form_normal_quantiles():
    # The lognormal p-quantile is exp(MU + SD * z_p); the density's quantiles must land on it.
    strikes, calls = _flat_chain()
    opt = option_density(strikes, calls, S, R, T)
    for p in (0.1, 0.5, 0.9):
        assert opt.quantiles((p,))[p] == pytest.approx(math.exp(MU + SD * norm.ppf(p)), rel=1e-3)
