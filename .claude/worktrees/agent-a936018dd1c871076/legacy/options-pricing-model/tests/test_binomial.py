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
    assert crr_price(50, 50, 5 / 12, 0.10, 0.40, PUT, AM, steps=2000) == pytest.approx(
        4.284, abs=0.01
    )


def test_expiry_returns_intrinsic():
    assert crr_price(120, 100, 0, 0.05, 0.2, CALL) == pytest.approx(20)


def test_default_steps_are_close_to_high_step_reference_american_put():
    # Issue #9: S=K=100, r=5%, vol 20%, T=1. Reference from a 3000-step tree is about 6.0901.
    default = crr_price(100, 100, 1.0, 0.05, 0.20, PUT, AM, steps=300)
    reference = crr_price(100, 100, 1.0, 0.05, 0.20, PUT, AM, steps=3000)
    assert default == pytest.approx(reference, abs=0.01)


@pytest.mark.parametrize("strike", [80, 100, 120])
@pytest.mark.parametrize("t", [1 / 12, 1.0, 2.0])
def test_default_steps_european_error_bound(strike, t):
    # Issue #9: at the default 300 steps the error against BSM is oscillatory and at most about
    # 0.0115 on this grid (vol 25%, r 5%; the worst case is K=100, T=2). The tolerance is stated
    # here so a change of default is caught. It is a measured bound, not a guarantee for other
    # inputs.
    default = crr_price(100, strike, t, 0.05, 0.25, CALL, EU)
    assert default == pytest.approx(bsm_price(100, strike, t, 0.05, 0.25, CALL), abs=0.0125)


@pytest.mark.parametrize("option_type", [CALL, PUT])
@pytest.mark.parametrize("vol", [0.10, 0.25, 0.50])
@pytest.mark.parametrize("strike", [80, 100, 120])
@pytest.mark.parametrize("t", [1 / 12, 0.5, 1.0, 2.0])
def test_default_steps_meet_european_tolerance_over_documented_grid(option_type, vol, strike, t):
    # Issue #9: the stated tolerance (binomial.EUROPEAN_TREE_TOLERANCE, 0.01 price units) for
    # European-equivalent CRR prices at the default step count, on the grid documented in
    # binomial.py (vol 10% to 50%, rate 5%, S=100).
    from options_platform.pricing.binomial import DEFAULT_TREE_STEPS, EUROPEAN_TREE_TOLERANCE

    assert DEFAULT_TREE_STEPS == 1001
    tree = crr_price(100, strike, t, 0.05, vol, option_type, EU)
    assert tree == pytest.approx(
        bsm_price(100, strike, t, 0.05, vol, option_type), abs=EUROPEAN_TREE_TOLERANCE
    )


def test_default_steps_is_documented_default_for_crr_price():
    # The default is the documented one: a call with no steps argument equals an explicit
    # DEFAULT_TREE_STEPS call.
    from options_platform.pricing.binomial import DEFAULT_TREE_STEPS

    assert crr_price(100, 95, 1.0, 0.05, 0.25, PUT, AM) == crr_price(
        100, 95, 1.0, 0.05, 0.25, PUT, AM, steps=DEFAULT_TREE_STEPS
    )


def test_default_steps_american_call_without_dividend_matches_bsm():
    # Issue #9 acceptance: at the default steps an American call with q=0 equals the European BSM
    # price.
    am = crr_price(100, 100, 1.0, 0.05, 0.25, CALL, AM)
    assert am == pytest.approx(bsm_price(100, 100, 1.0, 0.05, 0.25, CALL), abs=0.01)


def test_default_steps_strike_95_with_dividend_is_within_stated_tolerance():
    # Issue #9 example: strike 95, T=1, r=5%, vol 25%, q=2%. The 2000-step value is the reference.
    default = crr_price(100, 95, 1.0, 0.05, 0.25, PUT, EU, q=0.02)
    reference = crr_price(100, 95, 1.0, 0.05, 0.25, PUT, EU, q=0.02, steps=2000)
    assert default == pytest.approx(reference, abs=0.01)


@pytest.mark.parametrize("strike", [80, 100, 120])
@pytest.mark.parametrize("t", [1 / 12, 1.0, 2.0])
def test_leisen_reimer_european_matches_bsm_closely_at_101_steps(strike, t):
    # Issue #9: the smoothed scheme removes the CRR oscillation. Measured max error on this grid:
    # about 7e-5.
    from options_platform.pricing.binomial import leisen_reimer_price

    lr = leisen_reimer_price(100, strike, t, 0.05, 0.25, CALL, EU, steps=101)
    assert lr == pytest.approx(bsm_price(100, strike, t, 0.05, 0.25, CALL), abs=1e-3)


def test_leisen_reimer_american_put_is_close_to_high_step_reference():
    from options_platform.pricing.binomial import leisen_reimer_price

    # Same case as the issue: S=K=100, r=5%, vol 20%, T=1. The 3000-step CRR value is the reference
    # (about 6.0901).
    assert leisen_reimer_price(100, 100, 1.0, 0.05, 0.20, PUT, AM, steps=101) == pytest.approx(
        6.0901, abs=0.005
    )


def test_leisen_reimer_even_steps_are_raised_to_odd():
    from options_platform.pricing.binomial import leisen_reimer_price

    assert leisen_reimer_price(100, 100, 1.0, 0.05, 0.2, PUT, AM, steps=100) == leisen_reimer_price(
        100, 100, 1.0, 0.05, 0.2, PUT, AM, steps=101
    )
