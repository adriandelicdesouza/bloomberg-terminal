"""Forward, implied dividend and borrow from put-call parity (#106)."""

from __future__ import annotations

import math
from decimal import Decimal

import pytest
from surface_fixtures import RATE, SPOT, T_3M, black_call_put, forward_for, parity_pairs

from options_platform.surface.forwards import fit_forward


def test_recovers_known_forward_on_synthetic_chain() -> None:
    F = forward_for(T_3M)
    fit = fit_forward(SPOT, T_3M, RATE, parity_pairs(F, T_3M))
    assert fit.forward == pytest.approx(F, rel=1e-9)
    assert fit.discount_factor == pytest.approx(math.exp(-RATE * T_3M), rel=1e-9)
    assert fit.residual < 1e-9
    assert fit.implied_rate == pytest.approx(RATE, abs=1e-9)


def test_strikes_used_are_nearest_the_money_and_stored() -> None:
    F = forward_for(T_3M)
    fit = fit_forward(SPOT, T_3M, RATE, parity_pairs(F, T_3M), n_pairs=3)
    assert len(fit.strikes_used) == 3
    assert list(fit.strikes_used) == sorted(fit.strikes_used)
    assert all(abs(math.log(k / SPOT)) < 0.11 for k in fit.strikes_used)


def test_robust_to_one_bad_quote() -> None:
    F = forward_for(T_3M)
    pairs = parity_pairs(F, T_3M)
    K, c, p = pairs[3]
    pairs[3] = (K, c + 5.0, p)  # a 5-dollar fat finger on one call
    fit = fit_forward(SPOT, T_3M, RATE, pairs)
    assert fit.forward == pytest.approx(F, rel=1e-3)


def test_implied_dividend_matches_schedule_with_no_gap_or_borrow() -> None:
    # Build parity from a 1.00 dividend paid before expiry: forward = (S - PV) * exp(rT).
    pv = Decimal("1.00") * Decimal(str(math.exp(-RATE * 0.1)))
    F = (SPOT - float(pv)) * math.exp(RATE * T_3M)
    pairs = [(K, *black_call_put(F, K, T_3M, 0.25)) for K in (F * 0.95, F, F * 1.05)]
    fit = fit_forward(SPOT, T_3M, RATE, pairs, scheduled_dividend_pv=float(pv))
    assert fit.borrow == pytest.approx(0.0, abs=1e-9)
    assert fit.dividend_gap == pytest.approx(0.0, abs=1e-9)
    assert not fit.gap_flag
    assert not fit.hard_to_borrow


def test_gap_and_hard_to_borrow_flags() -> None:
    # Forward carries a 10% borrow cost, and the schedule has no dividend.
    F = SPOT * math.exp((RATE - 0.10) * T_3M)
    pairs = [(K, *black_call_put(F, K, T_3M, 0.25)) for K in (F * 0.95, F, F * 1.05)]
    fit = fit_forward(SPOT, T_3M, RATE, pairs)
    assert fit.borrow == pytest.approx(0.10, abs=1e-9)
    assert fit.hard_to_borrow
    assert fit.gap_flag


@pytest.mark.parametrize(
    "pairs, message",
    [
        ([(100.0, 1.0, 1.0)], "at least 3"),
        ([(100.0, 0.0, 1.0), (105.0, 1.0, 1.0), (110.0, 1.0, 1.0)], "at least 3"),
        ([(100.0, 1.0, 1.0), (100.0, 1.2, 1.2), (100.0, 1.1, 1.1)], "two distinct"),
        ([(0.0, 1.0, 1.0), (105.0, 1.0, 1.0), (110.0, 1.0, 1.0)], "strikes must be positive"),
        ([(100.0, math.nan, 1.0), (105.0, 1.0, 1.0), (110.0, 1.0, 1.0)], "mids finite"),
    ],
)
def test_rejects_unusable_input(pairs, message) -> None:
    with pytest.raises(ValueError, match=message):
        fit_forward(SPOT, T_3M, RATE, pairs)


def test_rejects_bad_spot_and_expiry_and_big_dividend() -> None:
    F = forward_for(T_3M)
    with pytest.raises(ValueError, match="positive"):
        fit_forward(0.0, T_3M, RATE, parity_pairs(F, T_3M))
    with pytest.raises(ValueError, match="exceed spot"):
        fit_forward(SPOT, T_3M, RATE, parity_pairs(F, T_3M), scheduled_dividend_pv=SPOT + 1)
    with pytest.raises(ValueError, match="sensible discount"):
        # C - P rises with K, so the parity slope is positive and the implied DF is negative.
        bad = [(K, 0.5 * K - 20.0, 10.0) for K in (95.0, 100.0, 105.0, 110.0)]
        fit_forward(SPOT, T_3M, RATE, bad)
