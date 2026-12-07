"""De-Americanise with CRR and discrete dividends (#107)."""

from __future__ import annotations

import math

import pytest

from options_platform.domain import ExerciseStyle, OptionType
from options_platform.pricing.binomial import crr_price
from options_platform.pricing.bsm import bsm_price
from options_platform.surface.deamericanise import deamericanise, escrowed_spot

SPOT, RATE, T = 100.0, 0.05, 0.5
STEPS = 301  # enough for the round trip, cheaper than the default in tests


def test_round_trip_american_put_with_dividend() -> None:
    divs = [(0.25, 1.0)]
    s_adj, _ = escrowed_spot(SPOT, RATE, T, divs)
    market = crr_price(
        s_adj, 105.0, T, RATE, 0.30, OptionType.PUT, ExerciseStyle.AMERICAN, 0.0, STEPS
    )
    out = deamericanise(market, SPOT, 105.0, T, RATE, OptionType.PUT, divs, steps=STEPS)
    assert out.american_iv == pytest.approx(0.30, abs=1e-6)
    assert out.early_exercise_premium > 0
    assert out.dividends_used == 1
    # European-equivalent price at its IV, plus the premium, is the market mid.
    euro = bsm_price(s_adj, 105.0, T, RATE, out.european_iv, OptionType.PUT)
    assert euro + out.early_exercise_premium == pytest.approx(market, abs=1e-4)


def test_round_trip_american_call_no_dividend_has_no_premium() -> None:
    market = crr_price(
        SPOT, 100.0, T, RATE, 0.22, OptionType.CALL, ExerciseStyle.AMERICAN, 0.0, STEPS
    )
    out = deamericanise(market, SPOT, 100.0, T, RATE, OptionType.CALL, steps=STEPS)
    assert out.american_iv == pytest.approx(0.22, abs=1e-6)
    assert abs(out.early_exercise_premium) < 1e-6
    # CRR and BSM differ by discretisation error at 301 steps, so this is not exact.
    assert out.european_iv == pytest.approx(out.american_iv, abs=5e-4)


def test_dividend_after_expiry_is_ignored() -> None:
    adj, used = escrowed_spot(SPOT, RATE, T, [(0.75, 2.0), (0.25, 1.0)])
    assert used == 1
    assert adj == pytest.approx(SPOT - math.exp(-RATE * 0.25))


def test_escrowed_spot_rejects_bad_inputs() -> None:
    with pytest.raises(ValueError, match="non-negative"):
        escrowed_spot(SPOT, RATE, T, [(0.1, -1.0)])
    with pytest.raises(ValueError, match="not positive"):
        escrowed_spot(SPOT, RATE, T, [(0.1, 200.0)])


def test_unreachable_mid_raises() -> None:
    # A mid above the American upper bound (the spot) has no vol that reproduces it.
    with pytest.raises(ValueError):
        deamericanise(150.0, SPOT, 100.0, T, RATE, OptionType.CALL, steps=STEPS)
    with pytest.raises(ValueError, match="positive"):
        deamericanise(0.0, SPOT, 100.0, T, RATE, OptionType.CALL, steps=STEPS)
