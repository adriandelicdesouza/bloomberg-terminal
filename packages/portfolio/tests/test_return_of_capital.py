"""Return of capital (#261, Canadian ACB, D31): basis reduction and excess gain."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

from portfolio.ledger import Realization, ReturnOfCapital, Trade, build_ledger


def _buy(id_: int, qty: str, price: str, fx: str = "1") -> Trade:
    return Trade(
        id=id_,
        account="A",
        instrument="X",
        side="buy",
        quantity=D(qty),
        price=D(price),
        trade_date=date(2026, 1, 2),
        fx_to_usd=D(fx),
    )


def _roc(
    id_: int, amount: str, day: int = 10, fx: str = "1", currency: str = "USD"
) -> ReturnOfCapital:
    return ReturnOfCapital(
        id=id_,
        instrument="X",
        amount=D(amount),
        trade_date=date(2026, 2, day),
        currency=currency,
        fx_to_usd=D(fx),
    )


def test_roc_below_acb_reduces_cost_and_realises_nothing():
    # ACB 10 x 100 = 1000. ROC 2/share = 20 reduces ACB to 980.
    res = build_ledger([_buy(1, "10", "100"), _roc(2, "2")])
    pos = res.positions[0]
    assert pos.cost_basis == D("980")
    assert pos.avg_cost == D("98")
    assert all(r.realized == 0 for r in res.realizations)
    assert res.lots[0].cost_per_unit == D("98.00000000")
    assert [c.amount for c in res.cash_flows if c.kind == "dividend"] == [D("20")]


def test_roc_above_acb_realises_excess_and_zeroes_basis():
    # ACB 1000. ROC 120 on 10 shares: 120 - 1000 would be negative, so use 150/share.
    # Distribution 10 x 150 = 1500. ACB removed = 1000. Excess 500 is a gain.
    res = build_ledger([_buy(1, "10", "100"), _roc(2, "150")])
    assert res.positions[0].cost_basis == D("0")
    assert res.positions[0].avg_cost == D("0")
    [gain] = [r for r in res.realizations if r.event_id == 2]
    assert gain.realized == D("500")
    assert gain.realized_usd == D("500")
    assert res.lots[0].cost_per_unit == D("0.00000000")


def test_roc_exactly_equal_to_acb_realises_nothing():
    res = build_ledger([_buy(1, "10", "100"), _roc(2, "100")])
    assert res.positions[0].cost_basis == D("0")
    assert all(r.realized == 0 for r in res.realizations)


def test_roc_after_partial_sale_uses_remaining_acb():
    # Buy 10 @100 (ACB 1000), sell 4 @90 (basis removed 400, realised -40).
    # Remaining ACB 600 on 6 shares. ROC 1/share = 6 removes 6 of ACB.
    sell = Trade(
        id=3,
        account="A",
        instrument="X",
        side="sell",
        quantity=D("4"),
        price=D("90"),
        trade_date=date(2026, 2, 1),
    )
    res = build_ledger([_buy(1, "10", "100"), sell, _roc(2, "1")])
    assert res.positions[0].quantity == D("6")
    assert res.positions[0].cost_basis == D("594")
    assert all(r.realized == 0 for r in res.realizations if r.event_id == 2)


def test_roc_usd_excess_uses_roc_date_fx():
    # Non-USD position: cost in native currency, USD basis at buy FX.
    buy = Trade(
        id=1,
        account="A",
        instrument="X",
        side="buy",
        quantity=D("10"),
        price=D("100"),
        trade_date=date(2026, 1, 2),
        currency="CAD",
        fx_to_usd=D("0.75"),
    )
    res = build_ledger([buy, _roc(2, "150", fx="0.8", currency="CAD")])
    [gain] = [r for r in res.realizations if r.event_id == 2]
    assert gain.realized == D("500")
    # Distribution in USD is 1500 * 0.8 = 1200; ACB in USD is 750 (1000 * 0.75).
    assert gain.realized_usd == D("450")


def test_roc_on_short_is_cash_only():
    short = Trade(
        id=1,
        account="A",
        instrument="X",
        side="sell_short",
        quantity=D("10"),
        price=D("100"),
        trade_date=date(2026, 1, 2),
    )
    res = build_ledger([short, _roc(2, "2")])
    assert res.positions[0].cost_basis == D("1000")
    assert [c.amount for c in res.cash_flows if c.kind == "dividend"] == [D("-20")]
    assert all(r.event_id != 2 for r in res.realizations)


def test_realization_type_is_unchanged():
    res = build_ledger([_buy(1, "1", "1"), _roc(2, "5")])
    assert all(isinstance(r, Realization) for r in res.realizations)
