"""Bond pricer (#103) against a flat zero curve stub."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal as D

import pytest
from portfolio.bonds import BondPricer, BondTerms, accrual_fraction, schedule


@dataclass(frozen=True)
class Flat:
    curve_date: date
    rate: D


def flat_rate(curve, on):
    return curve.rate, frozenset()


TODAY = date(2026, 11, 16)
NOTE = BondTerms(D("0.0425"), 2, "ACT/ACT", date(2024, 11, 15), date(2034, 11, 15))


def pricer(rate="0.04", env=None):
    return BondPricer(Flat(TODAY, D(rate)), flat_rate, env=env or {})


def test_schedule_rolls_back_from_maturity():
    prev, nxt = schedule(NOTE, TODAY)
    assert prev == date(2026, 11, 15)
    assert nxt[0] == date(2027, 5, 15) and nxt[-1] == date(2034, 11, 15)
    assert len(nxt) == 16


def test_accrual_day_counts():
    a, b = date(2026, 5, 15), date(2026, 11, 15)
    mid = date(2026, 8, 15)
    assert accrual_fraction(NOTE, a, mid, b) == D(92) / D(184)
    assert (
        accrual_fraction(BondTerms(D("0.05"), 2, "30/360", a, b), a, mid, b)
        == D(90) * 2 / 360
    )
    assert (
        accrual_fraction(BondTerms(D("0.05"), 2, "ACT/360", a, b), a, mid, b)
        == D(92) * 2 / 360
    )


def test_manual_par_price_gives_coupon_yield_and_known_duration():
    on = date(2026, 11, 15)  # a coupon date: no accrued
    p = pricer().price(NOTE, on, manual_clean=D(100))
    assert "manual" in p.labels and p.accrued == 0
    assert abs(p.ytm - D("0.0425")) < D("1e-9")
    y, n = D("0.02125"), 16
    mac = (1 + y) / y * (1 - 1 / (1 + y) ** n) / 2  # par bond Macaulay duration, years
    assert abs(p.modified_duration - mac / (1 + y)) < D("1e-8")
    assert abs(p.dv01 - p.modified_duration * 100 / 10000) < D("1e-9")


def test_model_price_moves_with_rates_and_accrues():
    low, high = pricer("0.03").price(NOTE, TODAY), pricer("0.05").price(NOTE, TODAY)
    assert low.dirty > high.dirty
    assert low.accrued == (D("2.125") * D(1) / D(181)).quantize(D("1e-10"))
    assert low.dirty - low.accrued == low.clean
    assert low.convexity > 0 and low.modified_duration > 0


def test_credit_spread_flag():
    risky = BondTerms(
        D("0.0425"), 2, "ACT/ACT", date(2024, 11, 15), date(2034, 11, 15), D("0.01")
    )
    off = pricer(env={}).price(risky, TODAY)
    base = pricer(env={}).price(NOTE, TODAY)
    assert "spread off" in off.labels and off.dirty == base.dirty
    on = pricer(env={"BOND_CREDIT_SPREAD_ENABLED": "1"}).price(risky, TODAY)
    assert "spread off" not in on.labels and on.dirty < base.dirty


def test_bad_inputs():
    with pytest.raises(ValueError):
        pricer().price(NOTE, date(2035, 1, 1))
    with pytest.raises(ValueError):
        pricer().price(
            BondTerms(D("0.04"), 3, "ACT/ACT", NOTE.issue_date, NOTE.maturity_date),
            TODAY,
        )
