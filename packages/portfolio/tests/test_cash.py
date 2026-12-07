"""Cash ledger (#100): YAML fixtures per cash kind, and direct error cases.

Fixtures live in fixtures/cash (trades and manual entries) and fixtures/corporate
(cash and stock dividends). Trade and split conversion reuses test_ledger.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest
from portfolio.cash import CashEntry, CashError, CashFlow, cash_balances
from portfolio.ledger import CashDividend, StockDividend, build_ledger
from test_ledger import _check, _d, _event
from yaml_subset import load_yaml_subset

FIXTURE_ROOT = Path(__file__).parent / "fixtures"
Q8 = D("0.00000001")


def _manual(raw: dict) -> CashEntry:
    return CashEntry(
        id=int(raw["id"]),
        account=raw["account"],
        currency=raw["currency"],
        amount=_d(raw["amount"]),
        kind=raw["kind"],
        entry_date=date.fromisoformat(raw["date"]),
        corrects_id=int(raw["corrects"]) if "corrects" in raw else None,
    )


def _convert(raw: dict):
    """Return (ledger event or None, manual cash entry or None)."""
    kind = raw["type"]
    if kind == "cash":
        return None, _manual(raw)
    if kind == "cash_dividend":
        return (
            CashDividend(
                id=int(raw["id"]),
                instrument=raw["instrument"],
                amount=_d(raw["amount"]),
                trade_date=date.fromisoformat(raw["date"]),
                currency=raw.get("currency", "USD"),
                pay_date=date.fromisoformat(raw["pay"]) if "pay" in raw else None,
            ),
            None,
        )
    if kind == "stock_dividend":
        return (
            StockDividend(
                id=int(raw["id"]),
                instrument=raw["instrument"],
                ratio=_d(raw["ratio"]),
                trade_date=date.fromisoformat(raw["date"]),
                value_per_share=_d(raw["value"]) if "value" in raw else None,
                currency=raw.get("currency", "USD"),
            ),
            None,
        )
    event = _event(raw)
    if kind == "trade" and "cash_kind" in raw:
        event = replace(event, cash_kind=raw["cash_kind"])
    return event, None


def _cases():
    for sub in ("cash", "corporate"):
        for path in sorted((FIXTURE_ROOT / sub).glob("*.yaml")):
            for case in load_yaml_subset(path.read_text()):
                yield pytest.param(case, id=f"{sub}/{path.stem}:{case['name']}")


@pytest.mark.parametrize("case", list(_cases()))
def test_fixture(case: dict) -> None:
    events, manual = [], []
    for raw in case["events"]:
        event, entry = _convert(raw)
        if event is not None:
            events.append(event)
        if entry is not None:
            manual.append(entry)
    result = build_ledger(events)
    expect = case["expect"]
    if "positions" in expect or "realized" in expect or "lots" in expect:
        _check(result, expect)
    if "cash_rows" in expect:
        assert len(cash_balances(manual, result.cash_flows)) == int(expect["cash_rows"])
    if "cash" in expect:
        got = {
            (b.account, b.currency): b.balance
            for b in cash_balances(manual, result.cash_flows)
        }
        want = {
            (row["account"], row["currency"]): _q(_d(row["balance"]))
            for row in expect["cash"]
        }
        assert got == want


def _q(value: D) -> D:
    return value.quantize(Q8)


# --- direct cash cases -----------------------------------------------------------


def _entry(eid, amount, kind="deposit", **kw) -> CashEntry:
    return CashEntry(
        id=eid,
        account="A",
        currency="USD",
        amount=D(amount),
        kind=kind,
        entry_date=date(2026, 1, 2),
        **kw,
    )


def test_zero_amount_is_rejected() -> None:
    with pytest.raises(CashError, match="must not be zero"):
        _entry(1, "0")


def test_bad_kind_is_rejected() -> None:
    with pytest.raises(CashError, match="bad kind"):
        _entry(1, "5", kind="bonus")


def test_self_correction_is_rejected() -> None:
    with pytest.raises(CashError, match="itself"):
        _entry(1, "5", corrects_id=1)


def test_reversal_must_mirror_amount() -> None:
    with pytest.raises(CashError, match="not the mirror"):
        cash_balances([_entry(1, "5"), _entry(2, "-4", corrects_id=1)], [])


def test_reversal_of_unknown_entry_is_rejected() -> None:
    with pytest.raises(CashError, match="unknown"):
        cash_balances([_entry(2, "-4", corrects_id=9)], [])


def test_reversal_cannot_be_corrected_again() -> None:
    entries = [
        _entry(1, "5"),
        _entry(2, "-5", corrects_id=1),
        _entry(3, "5", corrects_id=2),
    ]
    with pytest.raises(CashError, match="reversing entry"):
        cash_balances(entries, [])


def test_reversal_must_match_account() -> None:
    other = CashEntry(
        2, "B", "USD", D("-5"), "deposit", date(2026, 1, 3), corrects_id=1
    )
    with pytest.raises(CashError, match="does not match"):
        cash_balances([_entry(1, "5"), other], [])


def test_duplicate_manual_ids_are_rejected() -> None:
    with pytest.raises(CashError, match="unique"):
        cash_balances([_entry(1, "5"), _entry(1, "6")], [])


def test_manual_id_cannot_clash_with_trade_or_action_id() -> None:
    flow = CashFlow("A", "USD", D("10"), "dividend", date(2026, 3, 14), None, 7)
    with pytest.raises(CashError, match="clash"):
        cash_balances([_entry(7, "5")], [flow])


def test_dividend_reversal_is_per_account() -> None:
    flows = [
        CashFlow("A", "USD", D("5"), "dividend", date(2026, 3, 14), None, 7),
        CashFlow("B", "USD", D("3"), "dividend", date(2026, 3, 14), None, 7),
    ]
    rev = CashEntry(
        50, "B", "USD", D("-3"), "dividend", date(2026, 3, 20), corrects_id=7
    )
    got = {(b.account, b.balance) for b in cash_balances([rev], flows)}
    assert got == {("A", D("5")), ("B", D("0"))}


def test_dividend_cannot_be_reversed_twice() -> None:
    flows = [CashFlow("A", "USD", D("5"), "dividend", date(2026, 3, 14), None, 7)]
    revs = [
        CashEntry(
            50, "A", "USD", D("-5"), "dividend", date(2026, 3, 20), corrects_id=7
        ),
        CashEntry(
            51, "A", "USD", D("-5"), "dividend", date(2026, 3, 21), corrects_id=7
        ),
    ]
    with pytest.raises(CashError, match="already corrected"):
        cash_balances(revs, flows)


def test_trade_cash_cannot_be_reversed_by_cash_row() -> None:
    flow = CashFlow("A", "USD", D("-100"), "trade", date(2026, 1, 5), trade_id=3)
    rev = CashEntry(50, "A", "USD", D("100"), "trade", date(2026, 1, 6), corrects_id=3)
    with pytest.raises(CashError, match="unknown"):
        cash_balances([rev], [flow])


def test_cash_dividend_rejects_negative_amount() -> None:
    from portfolio.ledger import LedgerError, Trade

    buy = Trade(1, "A", "KO", "buy", D(1), D(10), date(2026, 1, 5))
    with pytest.raises(LedgerError, match="must not be negative"):
        build_ledger([buy, CashDividend(2, "KO", D("-1"), date(2026, 3, 1))])
