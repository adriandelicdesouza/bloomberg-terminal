"""Multi-asset trade multipliers: one rule for bonds and options, used by the ledger
and by NAV market value. Bond prices are per 100 face, so a bond buy costs
face x price / 100. Option premiums are per share, so they scale by the contract
multiplier. Hand-computed values are in each test."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

import pytest
from portfolio.instruments import BOND_PRICE_UNIT, trade_multiplier
from portfolio.ledger import Trade, build_ledger
from portfolio.nav import Marks, _market_value


def test_rule_per_kind():
    assert trade_multiplier("bond") == BOND_PRICE_UNIT == D("0.01")
    assert trade_multiplier("option", 100) == D(100)
    assert trade_multiplier("equity") == D(1)
    assert trade_multiplier("etf") == D(1)
    assert trade_multiplier("cash") == D(1)


def test_option_needs_a_positive_contract_multiplier():
    with pytest.raises(ValueError):
        trade_multiplier("option", None)
    with pytest.raises(ValueError):
        trade_multiplier("option", 0)


def test_bond_buy_costs_face_times_price_over_100():
    # 10,000 face at 98.50 = 9,850.00 in cash and cost basis.
    buy = Trade(
        id=1,
        account="A",
        instrument="bond",
        side="buy",
        quantity=D(10000),
        price=D("98.50"),
        trade_date=date(2026, 3, 2),
        multiplier=trade_multiplier("bond"),
    )
    pos = build_ledger([buy]).positions[0]
    assert pos.cost_basis == D("9850.00")


def test_bond_market_value_uses_the_same_multiplier():
    # Mark 99.00 on 10,000 face = 9,900.00. Without the multiplier it would be 990,000.
    buy = Trade(
        id=1,
        account="A",
        instrument="bond",
        side="buy",
        quantity=D(10000),
        price=D("98.50"),
        trade_date=date(2026, 3, 2),
        multiplier=trade_multiplier("bond"),
    )
    pos = build_ledger([buy]).positions[0]
    marks = Marks(
        prices={"bond": D("99.00")},
        multipliers={"bond": trade_multiplier("bond")},
    )
    assert _market_value(pos, marks) == D("9900.00")


def test_option_market_value_scales_by_contract_multiplier():
    # 5 contracts at 2.00 premium x 100 = 1,000.00 cost; mark 3.00 gives 1,500.00.
    buy = Trade(
        id=1,
        account="A",
        instrument="opt",
        side="buy",
        quantity=D(5),
        price=D("2.00"),
        trade_date=date(2026, 3, 2),
        multiplier=trade_multiplier("option", 100),
        cash_kind="option_premium",
    )
    pos = build_ledger([buy]).positions[0]
    assert pos.cost_basis == D("1000.00")
    marks = Marks(prices={"opt": D("3.00")}, multipliers={"opt": D(100)})
    assert _market_value(pos, marks) == D("1500.00")


def test_missing_multiplier_defaults_to_one_for_equities():
    buy = Trade(
        id=1,
        account="A",
        instrument="eq",
        side="buy",
        quantity=D(10),
        price=D("50"),
        trade_date=date(2026, 3, 2),
    )
    pos = build_ledger([buy]).positions[0]
    marks = Marks(prices={"eq": D("55")})
    assert _market_value(pos, marks) == D("550")
