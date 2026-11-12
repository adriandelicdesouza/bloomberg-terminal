import pytest

from options_platform.domain import ExerciseStyle, OptionType
from options_platform.pricing.binomial import crr_price
from options_platform.pricing.bsm import bsm_price

CALL = OptionType.CALL
PUT = OptionType.PUT
EU = ExerciseStyle.EUROPEAN
AM = ExerciseStyle.AMERICAN


@pytest.mark.parametrize("option_type", [CALL, PUT])
def test_european_converges_to_bsm(option_type):
    args = dict(spot=100, strike=105, t=0.75, rate=0.04, vol=0.25, option_type=option_type, q=0.02)
    tree = crr_price(exercise=EU, steps=800, **args)
    assert tree == pytest.approx(bsm_price(100, 105, 0.75, 0.04, 0.25, option_type, 0.02), abs=0.01)


def test_american_call_no_dividend_equals_european():
    am = crr_price(100, 90, 1.0, 0.05, 0.3, CALL, AM, q=0.0, steps=400)
    eu = crr_price(100, 90, 1.0, 0.05, 0.3, CALL, EU, q=0.0, steps=400)
    assert am == pytest.approx(eu, abs=1e-6)


def test_american_put_at_least_european():
    am = crr_price(100, 110, 1.0, 0.05, 0.3, PUT, AM, steps=400)
    eu = crr_price(100, 110, 1.0, 0.05, 0.3, PUT, EU, steps=400)
    assert am > eu


def test_american_put_known_value():
    # Converged CRR value for S=K=50, r=10%, sigma=40%, T=5/12 (about 4.284)
    assert crr_price(50, 50, 5 / 12, 0.10, 0.40, PUT, AM, steps=2000) == pytest.approx(4.284, abs=0.01)


def test_expiry_returns_intrinsic():
    assert crr_price(120, 100, 0, 0.05, 0.2, CALL) == pytest.approx(20)

def test_default_steps_are_close_to_high_step_reference_american_put():
    # Issue #9: S=K=100, r=5%, vol 20%, T=1. Reference from a 3000-step tree is about 6.0901.
    default = crr_price(100, 100, 1.0, 0.05, 0.20, PUT, AM, steps=300)
    reference = crr_price(100, 100, 1.0, 0.05, 0.20, PUT, AM, steps=3000)
    assert default == pytest.approx(reference, abs=0.01)

