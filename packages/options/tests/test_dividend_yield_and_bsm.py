"""Dividend yield in pricing and implied vol (ported from the legacy tests/test_dividends.py).

The pricing tests use values checked against an independent Black-Scholes calculation. The
trailing yield is the platform's pure function in options_platform.data.market_data.
"""

from datetime import date

import pytest

from options_platform.data.market_data import trailing_dividend_yield
from options_platform.domain import OptionType
from options_platform.pricing.bsm import bsm_price
from options_platform.pricing.implied_vol import solve_implied_vol


def test_bsm_call_with_and_without_dividends():
    assert bsm_price(100, 100, 1, 0.05, 0.20, OptionType.CALL, 0.0) == pytest.approx(
        10.4506, abs=1e-4
    )
    assert bsm_price(100, 100, 1, 0.05, 0.20, OptionType.CALL, 0.03) == pytest.approx(
        8.6525, abs=1e-4
    )


def test_implied_vol_needs_the_dividend_yield():
    px = bsm_price(100, 100, 1, 0.05, 0.25, OptionType.CALL, 0.03)
    with_q = solve_implied_vol(px, lambda v: bsm_price(100, 100, 1, 0.05, v, OptionType.CALL, 0.03))
    without_q = solve_implied_vol(
        px, lambda v: bsm_price(100, 100, 1, 0.05, v, OptionType.CALL, 0.0)
    )
    assert with_q == pytest.approx(0.25, abs=1e-6)
    assert without_q < 0.24  # ignoring q understates the vol


def test_trailing_yield_sums_the_last_365_days_over_spot():
    today = date(2026, 11, 23)
    divs = [(date(2026, 2, 1), 0.5), (date(2026, 8, 1), 0.5), (date(2024, 1, 1), 9.0)]
    assert trailing_dividend_yield(divs, 100.0, today) == pytest.approx(0.01)


def test_non_payer_is_zero_not_unknown():
    assert trailing_dividend_yield([], 80.0, date(2026, 11, 23)) == 0.0


def test_unknown_spot_is_unknown():
    assert trailing_dividend_yield([(date(2026, 2, 1), 1.0)], None, date(2026, 11, 23)) is None
