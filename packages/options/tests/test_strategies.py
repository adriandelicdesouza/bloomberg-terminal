"""Payoff, profit and breakeven checks for option strategies, with values worked out by hand.

All numbers are per share at expiry. Premiums are positive prices; the builders set the direction.
"""

import numpy as np
import pytest

from options_platform.strategies import (
    Leg,
    bear_put_spread,
    breakevens,
    bull_call_spread,
    intrinsic_payoff,
    long_call,
    long_put,
    long_straddle,
    long_strangle,
    net_premium,
    price_grid,
    profit,
    short_call,
    short_put,
    short_straddle,
    short_strangle,
)


def assert_profit_at(legs, prices, expected):
    got = profit(legs, np.array(prices, dtype=float))
    assert got == pytest.approx(np.array(expected, dtype=float), abs=1e-12)


def assert_breakevens(legs, expected):
    got = breakevens(legs)
    assert len(got) == len(expected), got
    assert got == pytest.approx(expected, abs=1e-9)


def test_long_call_strike_100_premium_5():
    # profit = max(S - 100, 0) - 5
    legs = long_call(100, premium=5)
    assert_profit_at(legs, [90, 100, 105, 120], [-5, -5, 0, 15])
    assert_breakevens(legs, [105.0])
    assert net_premium(legs) == pytest.approx(5)


def test_short_put_strike_50_premium_2():
    # profit = 2 - max(50 - S, 0)
    legs = short_put(50, premium=2)
    assert_profit_at(legs, [40, 48, 50, 60], [-8, 0, 2, 2])
    assert_breakevens(legs, [48.0])
    assert net_premium(legs) == pytest.approx(-2)


def test_long_put_strike_100_premium_5_breakeven_is_below_strike():
    # profit = max(100 - S, 0) - 5; the only root is on the left-hand tail at 95
    legs = long_put(100, premium=5)
    assert_profit_at(legs, [80, 95, 100], [15, 0, -5])
    assert_breakevens(legs, [95.0])


def test_short_call_strike_100_premium_5_naked_breakeven_on_right_tail():
    # profit = 5 - max(S - 100, 0); profit is -15 at 120
    legs = short_call(100, premium=5)
    assert_profit_at(legs, [90, 105, 120], [5, 0, -15])
    assert_breakevens(legs, [105.0])


def test_bull_call_spread_100_110_debit_5():
    # buy 100 call at 8, sell 110 call at 3: net debit 5, max profit 5, max loss -5
    legs = bull_call_spread(100, 110, low_premium=8, high_premium=3)
    assert_profit_at(legs, [95, 100, 105, 110, 130], [-5, -5, 0, 5, 5])
    assert_breakevens(legs, [105.0])
    assert net_premium(legs) == pytest.approx(5)


def test_bear_put_spread_100_90_debit_4():
    # buy 100 put at 7, sell 90 put at 3: net debit 4, max profit 10 - 4 = 6 below 90
    legs = bear_put_spread(90, 100, low_premium=3, high_premium=7)
    assert_profit_at(legs, [80, 90, 96, 100], [6, 6, 0, -4])
    assert_breakevens(legs, [96.0])
    assert net_premium(legs) == pytest.approx(4)


def test_long_straddle_100_call_6_put_5():
    # total premium 11: breakevens at 100 -/+ 11
    legs = long_straddle(100, call_premium=6, put_premium=5)
    assert_profit_at(legs, [80, 89, 100, 111, 120], [9, 0, -11, 0, 9])
    assert_breakevens(legs, [89.0, 111.0])
    assert net_premium(legs) == pytest.approx(11)


def test_short_straddle_100_mirrors_long_straddle():
    legs = short_straddle(100, call_premium=6, put_premium=5)
    assert_profit_at(legs, [80, 100, 120], [-9, 11, -9])
    assert_breakevens(legs, [89.0, 111.0])
    assert net_premium(legs) == pytest.approx(-11)


def test_long_strangle_put_90_call_110_premiums_3_and_4():
    # total premium 7: flat loss of 7 between the strikes, breakevens 83 and 117
    legs = long_strangle(90, 110, put_premium=3, call_premium=4)
    assert_profit_at(legs, [80, 90, 100, 110, 120], [3, -7, -7, -7, 3])
    assert_breakevens(legs, [83.0, 117.0])


def test_short_strangle_put_90_call_110_premiums_3_and_4():
    legs = short_strangle(90, 110, put_premium=3, call_premium=4)
    assert_profit_at(legs, [80, 100, 120], [-3, 7, -3])
    assert_breakevens(legs, [83.0, 117.0])


def test_intrinsic_payoff_excludes_premium():
    # short 100 call, grid 90..130: intrinsic is -max(S-100, 0)
    legs = short_call(100, premium=5)
    got = intrinsic_payoff(legs, np.array([90.0, 100.0, 110.0, 130.0]))
    assert got == pytest.approx([0, 0, -10, -30])


def test_straddle_payoff_on_explicit_grid():
    # long straddle 100 at 11: intrinsic at 0 is the put, 100
    legs = long_straddle(100, call_premium=6, put_premium=5)
    got = profit(legs, np.array([0.0, 50.0, 100.0, 150.0]))
    assert got == pytest.approx([89, 39, -11, 39])


def test_price_grid_contains_every_strike():
    legs = long_strangle(90, 110, put_premium=3, call_premium=4)
    grid = price_grid(legs, points=5, pad=0.0)
    assert {90.0, 110.0}.issubset(set(grid.tolist()))
    assert grid[0] == 0.0
    assert grid[-1] == pytest.approx(110.0)


def test_leg_validation_rejects_bad_inputs():
    with pytest.raises(ValueError):
        Leg("future", 100, 1)
    with pytest.raises(ValueError):
        Leg("call", 0, 1)
    with pytest.raises(ValueError):
        Leg("call", 100, 0)
    with pytest.raises(ValueError):
        Leg("call", 100, 1, premium=-1)
    with pytest.raises(ValueError):
        Leg("call", 100, 1, quantity=0)


def test_spread_builders_reject_unordered_strikes():
    with pytest.raises(ValueError):
        bull_call_spread(110, 100, 1, 1)
    with pytest.raises(ValueError):
        long_strangle(110, 90, 1, 1)


def test_empty_position_and_bad_grid_are_rejected():
    with pytest.raises(ValueError):
        profit([], np.array([1.0]))
    with pytest.raises(ValueError):
        profit(long_call(100), np.array([-1.0]))
    with pytest.raises(ValueError):
        intrinsic_payoff(long_call(100), np.array([]))
