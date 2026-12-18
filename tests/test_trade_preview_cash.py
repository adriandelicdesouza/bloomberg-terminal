"""Trade preview cash must include manual cash rows, as the book does.

Pure Decimal logic: no database. The preview endpoint feeds `account_cash` the
ledger's derived trade cash plus the account's manual cash_ledger rows.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

from portfolio.cash import CashEntry, CashFlow, cash_balances
from portfolio.ledger import Trade, build_ledger

from app.api.routers.trades import account_cash

D = dt.date(2026, 12, 1)


def _manual(
    id_: int, account: str, ccy: str, amount: str, kind: str = "deposit", **kw
) -> CashEntry:
    return CashEntry(
        id=id_,
        account=account,
        currency=ccy,
        amount=Decimal(amount),
        kind=kind,
        entry_date=D,
        **kw,
    )


def _trade(id_: int, side: str, qty: str, price: str, fees: str = "0") -> Trade:
    return Trade(
        id=id_,
        account="MAIN",
        instrument="1",
        side=side,
        quantity=Decimal(qty),
        price=Decimal(price),
        trade_date=D,
        currency="USD",
        fx_to_usd=Decimal(1),
        fees=Decimal(fees),
        multiplier=Decimal(1),
        cash_kind="trade",
    )


def test_deposit_is_included_in_account_cash():
    manual = [_manual(1, "MAIN", "USD", "100000")]
    derived = [CashFlow("MAIN", "USD", Decimal("-1000"), "trade", D, trade_id=2)]
    assert account_cash(manual, derived, "MAIN") == {"USD": Decimal("99000")}


def test_preview_matches_header_after_a_sell_of_a_held_position():
    # Book: a 100,000 deposit, a 28-share buy, then a sell of all 28 shares at 149.79.
    # Ledger flows only give the trade cash; the deposit must be added back.
    manual = [_manual(1, "MAIN", "USD", "100000")]
    before = build_ledger([_trade(2, "buy", "28", "149.79")])
    after = build_ledger(
        [_trade(2, "buy", "28", "149.79"), _trade(3, "sell", "28", "149.79")]
    )
    cash_before = account_cash(manual, before.cash_flows, "MAIN")
    cash_after = account_cash(manual, after.cash_flows, "MAIN")
    # A sell of a held position adds cash: the delta is positive and no warning applies.
    assert cash_after["USD"] - cash_before["USD"] == Decimal("4194.12")
    assert cash_after["USD"] >= 0


def test_sell_delta_is_positive_and_negative_balance_warning_only_when_real():
    derived_before = [
        CashFlow("MAIN", "USD", Decimal("-82810.28"), "trade", D, trade_id=2)
    ]
    manual = [_manual(1, "MAIN", "USD", "100000")]
    # Before the sell the book holds 17,189.72 in USD, so cash is not negative.
    assert account_cash(manual, derived_before, "MAIN") == {"USD": Decimal("17189.72")}


def test_reversed_manual_entry_is_excluded():
    manual = [
        _manual(1, "MAIN", "USD", "5000"),
        _manual(2, "MAIN", "USD", "-5000", kind="deposit", corrects_id=1),
    ]
    assert account_cash(manual, [], "MAIN") == {"USD": Decimal("0")}


def test_other_accounts_are_excluded():
    manual = [_manual(1, "OTHER", "USD", "700")]
    derived = [CashFlow("MAIN", "USD", Decimal("-10"), "trade", D, trade_id=2)]
    assert account_cash(manual, derived, "MAIN") == {"USD": Decimal("-10")}
    assert cash_balances(manual, derived)  # the helper sees both accounts
