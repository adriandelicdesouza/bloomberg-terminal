"""P&L reconciliation identity (issue #101, D24). CI gate, never weaken.

    Σ realized + Σ unrealized + Σ income = NAV(end) − Σ net external flows

checked per native currency, and in USD with the FX effect shown separately.
Every fixture below has its expected numbers computed by hand in the comment
above it. The gate must fail on a seeded error.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

import pytest
from portfolio.cash import CashEntry
from portfolio.ledger import CashDividend, Trade
from portfolio.nav import Marks, ReconciliationError, reconcile

END = date(2026, 3, 31)


def buy(i, inst, qty, price, d, fees="0", ccy="USD", fx="1", side="buy"):
    return Trade(
        id=i,
        account="A",
        instrument=inst,
        side=side,
        quantity=D(qty),
        price=D(price),
        trade_date=date.fromisoformat(d),
        currency=ccy,
        fx_to_usd=D(fx),
        fees=D(fees),
    )


def cash(i, ccy, amount, kind, d):
    return CashEntry(
        id=i,
        account="A",
        currency=ccy,
        amount=D(amount),
        kind=kind,
        entry_date=date.fromisoformat(d),
    )


def gate(events, manual, prices, fx, multipliers=None):
    marks = Marks(
        prices={k: D(v) for k, v in prices.items()}, multipliers=multipliers or {}
    )
    return reconcile(events, manual, marks, {k: D(v) for k, v in fx.items()}, END)


def test_buys_sells_partial_close_usd():
    # buy 10@100 fee 5 -> cost 1005. sell 4@120 fee 2 -> 478 proceeds, removes 402,
    # realised 76.
    # 6 sh left, cost 603, mark 110 -> MV 660, unrealised 57. Cash: 1000 - 1005 + 478 =
    # 473.
    # NAV = 473 + 660 = 1133. External 1000. pnl = 76 + 57 = 133 = 1133 - 1000.
    events = [
        buy(1, "AAPL", "10", "100", "2026-01-05", fees="5"),
        buy(3, "AAPL", "4", "120", "2026-02-01", fees="2", side="sell"),
    ]
    r = gate(
        events,
        [cash(101, "USD", "1000", "deposit", "2026-01-02")],
        {"AAPL": "110"},
        {"USD": "1"},
    )
    c = r.native["USD"]
    assert c.realized == D(76)
    assert c.unrealized == D(57)
    assert c.income == D(0)
    assert c.external == D(1000)
    assert c.nav_end == D(1133)
    assert r.fx_effect_usd == D(0)
    r.assert_holds()


def test_short_sale_usd():
    # sell_short 10@50 -> proceeds 500. Mark 40: MV -400, unrealised 100. Cash 500, NAV
    # 100.
    events = [buy(1, "XYZ", "10", "50", "2026-01-05", side="sell_short")]
    r = gate(events, [], {"XYZ": "40"}, {"USD": "1"})
    assert r.native["USD"].unrealized == D(100)
    assert r.native["USD"].nav_end == D(100)
    r.assert_holds()


def test_cad_buy_with_fx_move_separates_fx_effect():
    # buy 10 CAD@50 fx 0.75 -> cost CAD 500, USD 375. Mark CAD 55, fx_end 0.8.
    # Native: NAV CAD = -500 + 550 = 50, unrealised CAD 50, identity holds.
    # USD: NAV = 50 * 0.8 = 40. Unrealised USD = 550*0.8 - 375 = 65.
    # FX effect = 40 - 65 = -25.
    events = [buy(1, "SHOP", "10", "50", "2026-01-05", ccy="CAD", fx="0.75")]
    r = gate(events, [], {"SHOP": "55"}, {"CAD": "0.8"})
    assert r.native["CAD"].nav_end == D(50)
    assert r.native["CAD"].unrealized == D(50)
    assert r.usd.unrealized == D(65)
    assert r.fx_effect_usd == D(-25)
    r.assert_holds()


def test_constant_fx_gives_zero_fx_effect():
    # Same CAD book with fx constant at 0.75: the FX effect must be zero.
    events = [buy(1, "SHOP", "10", "50", "2026-01-05", ccy="CAD", fx="0.75")]
    r = gate(events, [], {"SHOP": "55"}, {"CAD": "0.75"})
    assert r.fx_effect_usd == D(0)
    r.assert_holds()


def test_cash_dividend_is_income():
    # buy 10@100 -> cost 1000. Dividend 2/sh paid on 10 sh = 20 cash. Mark 100.
    # NAV = -1000 + 20 + 1000 = 20. Income 20, unrealised 0. pnl 20.
    events = [
        buy(1, "AAPL", "10", "100", "2026-01-05"),
        CashDividend(id=5, instrument="AAPL", amount=D(2), trade_date=date(2026, 2, 1)),
    ]
    r = gate(
        events,
        [cash(101, "USD", "1000", "deposit", "2026-01-02")],
        {"AAPL": "100"},
        {"USD": "1"},
    )
    assert r.native["USD"].income == D(20)
    assert r.native["USD"].nav_end == D(1020)
    r.assert_holds()


def test_manual_fee_and_coupon_are_pnl():
    # Deposit 1000. Fee -15 (P&L). Coupon 25 (income). NAV = 1010, pnl = 10.
    manual = [
        cash(101, "USD", "1000", "deposit", "2026-01-02"),
        cash(102, "USD", "-15", "fee", "2026-01-31"),
        cash(103, "USD", "25", "coupon", "2026-02-01"),
    ]
    r = gate([], manual, {}, {"USD": "1"})
    assert r.native["USD"].income == D(10)
    assert r.native["USD"].external == D(1000)
    assert r.native["USD"].nav_end == D(1010)
    r.assert_holds()


def test_missing_mark_is_refused_not_zeroed():
    # A held position with no end-of-period mark must raise, never value at zero.
    events = [buy(1, "AAPL", "10", "100", "2026-01-05")]
    with pytest.raises(ReconciliationError):
        gate(
            events,
            [cash(101, "USD", "1000", "deposit", "2026-01-02")],
            {},
            {"USD": "1"},
        )


def test_seeded_error_in_income_breaks_the_gate():
    # Corrupt the income term of a valid reconciliation. assert_holds must raise.
    events = [
        buy(1, "AAPL", "10", "100", "2026-01-05"),
        CashDividend(id=5, instrument="AAPL", amount=D(2), trade_date=date(2026, 2, 1)),
    ]
    r = gate(
        events,
        [cash(101, "USD", "1000", "deposit", "2026-01-02")],
        {"AAPL": "100"},
        {"USD": "1"},
    )
    from dataclasses import replace

    from portfolio.nav import Reconciliation

    broken_c = replace(r.native["USD"], income=D(19))
    broken = Reconciliation(
        end=r.end,
        native={"USD": broken_c},
        usd=r.usd,
        fx_effect_usd=r.fx_effect_usd,
        nav=r.nav,
        ledger=r.ledger,
    )
    with pytest.raises(ReconciliationError):
        broken.assert_holds()
