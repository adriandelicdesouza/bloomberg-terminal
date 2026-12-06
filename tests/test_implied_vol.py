import itertools

import pytest

from options_platform.domain import OptionType
from options_platform.pricing.bsm import bsm_price
from options_platform.pricing.implied_vol import bsm_implied_vol
from options_platform.pricing.signals import mispricing
from options_platform.pricing.smile import smile

CALL = OptionType.CALL
PUT = OptionType.PUT


@pytest.mark.parametrize("option_type", [CALL, PUT])
@pytest.mark.parametrize("vol", [0.05, 0.2, 0.8])
def test_iv_round_trip(option_type, vol):
    price = bsm_price(100, 110, 0.5, 0.03, vol, option_type, 0.01)
    iv = bsm_implied_vol(price, 100, 110, 0.5, 0.03, option_type, 0.01)
    assert iv == pytest.approx(vol, abs=1e-6)


def test_iv_rejects_price_below_intrinsic():
    with pytest.raises(ValueError):
        bsm_implied_vol(0.5, 100, 90, 1.0, 0.05, CALL)  # intrinsic is 10


def test_iv_rejects_price_above_upper_bound():
    with pytest.raises(ValueError):
        bsm_implied_vol(200, 100, 100, 1.0, 0.05, CALL)


def test_mispricing_gaps():
    s = mispricing(model_price=5.0, market_price=4.0, model_vol=0.20, market_iv=0.25)
    assert s.price_gap == pytest.approx(1.0)
    assert s.price_gap_pct == pytest.approx(0.25)
    assert s.iv_gap == pytest.approx(-0.05)


def test_mispricing_without_iv():
    s = mispricing(model_price=5.0, market_price=0.0)
    assert s.price_gap_pct is None
    assert s.iv_gap is None


def test_smile_flat_vol_and_sorted():
    vol = 0.22
    quotes = [(k, CALL, bsm_price(100, k, 0.25, 0.02, vol, CALL)) for k in (110, 90, 100)]
    pts = smile(quotes, 100, 0.25, 0.02)
    assert [p.strike for p in pts] == [90, 100, 110]
    for p in pts:
        assert p.implied_vol == pytest.approx(vol, abs=1e-5)


def test_smile_marks_unsolvable_points_none():
    pts = smile([(100, CALL, 0.0)], 100, 0.25, 0.02)
    assert pts[0].implied_vol is None

def test_iv_refuses_root_where_price_ignores_vol():
    # Issue #3: deep ITM, one hour to expiry, true vol 1%. Vega is zero, so the old solver
    # returned the 1e-4 lower bound silently. It must now refuse.
    price = bsm_price(100, 50, 1 / 8760, -0.01, 0.01, CALL)
    with pytest.raises(ValueError):
        bsm_implied_vol(price, 100, 50, 1 / 8760, -0.01, CALL)


def test_iv_refuses_interior_root_with_near_zero_vega():
    # Issue #3: deep ITM call, two years, true vol 1%, returned 0.00999 with vega near 1e-10.
    price = bsm_price(100, 100, 2.0, 0.05, 0.01, CALL)
    with pytest.raises(ValueError):
        bsm_implied_vol(price, 100, 100, 2.0, 0.05, CALL)


def test_iv_refusal_names_the_vega_reason():
    # Issue #3: the refusal must say why, so callers can show "no implied vol" with a cause.
    price = bsm_price(100, 100, 2.0, 0.05, 0.01, CALL)
    with pytest.raises(ValueError, match="vega"):
        bsm_implied_vol(price, 100, 100, 2.0, 0.05, CALL)


def test_iv_grid_never_returns_a_silently_wrong_vol():
    # Issue #3: over a grid of BSM prices the solver either recovers the true vol or raises.
    # Before the vega guard, about 1 in 5 of the near-zero-vega cases returned a wrong vol.
    solved = refused = 0
    grid = itertools.product(
        [0.01, 0.05, 0.2, 0.8],   # true vol
        [50.0, 100.0, 150.0],     # strike
        [1 / 365, 0.25, 2.0],     # years to expiry
        [0.0, 0.05],              # rate
        [CALL, PUT],
    )
    for vol, k, t, r, ot in grid:
        price = bsm_price(100, k, t, r, vol, ot, 0.0)
        try:
            iv = bsm_implied_vol(price, 100, k, t, r, ot, 0.0)
        except ValueError:
            refused += 1
            continue
        assert iv == pytest.approx(vol, abs=1e-4), (vol, k, t, r, ot)
        solved += 1
    assert solved > 0
    assert refused > 0


def test_iv_normal_vega_round_trip_unchanged():
    price = bsm_price(100, 100, 0.25, 0.02, 0.35, CALL)
    assert bsm_implied_vol(price, 100, 100, 0.25, 0.02, CALL) == pytest.approx(0.35, abs=1e-6)


def test_mispricing_iv_gap_is_model_minus_market_when_model_is_lower():
    # Issue #18: same convention as price_gap (model minus market), so the sign flips with the side.
    s = mispricing(model_price=4.0, market_price=5.0, model_vol=0.25, market_iv=0.20)
    assert s.price_gap == pytest.approx(-1.0)
    assert s.iv_gap == pytest.approx(0.05)
