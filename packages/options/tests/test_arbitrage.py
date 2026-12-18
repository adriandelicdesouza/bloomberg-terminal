"""Unit tests for structural no-arbitrage checks (#680)."""

from __future__ import annotations

import math

import pytest

from options_platform.domain import OptionType
from options_platform.pricing.bsm import bsm_price
from options_platform.surface.arbitrage import (
    check_calendar_total_variance,
    check_put_call_parity,
    check_vertical_monotonicity,
)


def test_clean_chain_produces_zero_flags() -> None:
    spot = 100.0
    rate = 0.04
    t = 0.5
    vol = 0.22
    df = math.exp(-rate * t)
    forward = spot / df

    strikes = [85.0, 90.0, 95.0, 100.0, 105.0, 110.0, 115.0]
    calls = [(k, bsm_price(spot, k, t, rate, vol, OptionType.CALL, 0.0)) for k in strikes]
    puts = [(k, bsm_price(spot, k, t, rate, vol, OptionType.PUT, 0.0)) for k in strikes]
    pairs = [(k, c, p) for (k, c), (_, p) in zip(calls, puts, strict=True)]

    assert check_put_call_parity(pairs, forward, df) == []
    assert check_vertical_monotonicity(calls, "C") == []
    assert check_vertical_monotonicity(puts, "P") == []
    assert (
        check_calendar_total_variance(
            [
                ("2026-03-20", 0.25, 0.20),
                ("2026-06-19", 0.50, 0.20),
                ("2026-09-18", 0.75, 0.21),
            ]
        )
        == []
    )


def test_put_call_parity_violation_flagged() -> None:
    forward = 102.0
    df = 0.98
    # Exact parity at K=100: C - P = 0.98 * (102 - 100) = 1.96
    # Clean: C=5.00, P=3.04 -> diff=1.96
    # Violated: C=5.50, P=3.04 -> diff=2.46, residual=+0.50
    # Violated negative: C=4.70, P=3.04 -> diff=1.66, residual=-0.30
    pairs = [
        (95.0, 8.90, 2.04),  # 0.98 * 7 = 6.86 -> exact
        (100.0, 5.50, 3.04),  # residual = +0.50
        (105.0, 2.70, 5.94),  # 0.98 * -3 = -2.94 -> C-P = -3.24 -> residual = -0.30
    ]

    flags = check_put_call_parity(pairs, forward, df, tolerance=0.05)
    assert len(flags) == 2

    assert flags[0].strike == 100.0
    assert flags[0].residual == pytest.approx(0.50)
    assert flags[0].implied_forward == pytest.approx(100.0 + (5.50 - 3.04) / 0.98)

    assert flags[1].strike == 105.0
    assert flags[1].residual == pytest.approx(-0.30)
    assert flags[1].implied_forward == pytest.approx(105.0 + (2.70 - 5.94) / 0.98)


def test_put_call_parity_validation() -> None:
    with pytest.raises(ValueError, match="discount_factor"):
        check_put_call_parity([], 100.0, 0.0)
    with pytest.raises(ValueError, match="tolerance"):
        check_put_call_parity([], 100.0, 0.99, tolerance=-0.01)


def test_vertical_monotonicity_call_and_put_violations() -> None:
    # Unsorted input; calls should be non-increasing in strike.
    # At 95->100: 5.00 -> 5.25 violates by 0.25.
    call_quotes = [(105.0, 2.50), (95.0, 5.00), (100.0, 5.25)]
    call_flags = check_vertical_monotonicity(call_quotes, "C", tolerance=0.01)
    assert len(call_flags) == 1
    assert call_flags[0].right == "C"
    assert call_flags[0].low_strike == 95.0
    assert call_flags[0].high_strike == 100.0
    assert call_flags[0].violation == pytest.approx(0.25)

    # Puts should be non-decreasing in strike.
    # At 95->100: 2.20 -> 2.00 violates by 0.20.
    put_quotes = [(95.0, 2.20), (100.0, 2.00), (105.0, 4.10)]
    put_flags = check_vertical_monotonicity(put_quotes, "put", tolerance=0.01)
    assert len(put_flags) == 1
    assert put_flags[0].right == "P"
    assert put_flags[0].low_strike == 95.0
    assert put_flags[0].high_strike == 100.0
    assert put_flags[0].violation == pytest.approx(0.20)


def test_calendar_total_variance_inversion() -> None:
    # Unsorted expiries: near T=0.25 has w = 0.40^2 * 0.25 = 0.040
    # far T=0.50 has w = 0.20^2 * 0.50 = 0.020 -> inversion of 0.020
    slices = [
        ("2026-09-18", 0.75, 0.25),  # w = 0.046875 (> 0.020, clean vs 0.50)
        ("2026-06-19", 0.50, 0.20),  # w = 0.020
        ("2026-03-20", 0.25, 0.40),  # w = 0.040
    ]
    flags = check_calendar_total_variance(slices)
    assert len(flags) == 1
    assert flags[0].near_expiry == "2026-03-20"
    assert flags[0].far_expiry == "2026-06-19"
    assert flags[0].near_val == pytest.approx(0.04)
    assert flags[0].far_val == pytest.approx(0.02)
    assert flags[0].violation == pytest.approx(0.02)
