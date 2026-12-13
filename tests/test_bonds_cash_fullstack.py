"""Tests for bond instrument creation/validation and cash ledger entry validation."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app.api.routers.instruments import BondTermsIn, InstrumentIn, create_instrument
from app.api.routers.pf import MANUAL_CASH_KINDS, CashEntryIn


def test_create_bond_rejects_maturity_before_issue():
    body = InstrumentIn(
        kind="bond",
        display_symbol="UST10Y",
        name="US Treasury 10Y",
        native_currency="USD",
        source="test",
        bond_terms=BondTermsIn(
            issuer="US Treasury",
            coupon_rate=Decimal("0.0425"),
            coupon_frequency=2,
            day_count="ACT/ACT",
            issue_date=dt.date(2026, 5, 15),
            maturity_date=dt.date(2026, 5, 15),
            face=Decimal("100"),
            currency="USD",
        ),
    )
    with pytest.raises(HTTPException) as exc:
        create_instrument(body, session=None)  # type: ignore[arg-type]
    assert exc.value.status_code == 422
    assert exc.value.detail["code"] == "bad_bond_terms"


def test_cash_entry_schema_and_kinds():
    assert set(MANUAL_CASH_KINDS) == {
        "deposit",
        "withdrawal",
        "fee",
        "coupon",
        "interest",
        "fx_conversion",
    }
    entry = CashEntryIn(
        account="MAIN",
        currency="USD",
        kind="deposit",
        amount="1000.00",
        entry_date=dt.date(2026, 12, 10),
    )
    assert entry.kind == "deposit"
    assert entry.amount == "1000.00"
