"""Peer inputs from annual 10-K facts (issue #719, PR 1 of 3)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from erp_engine.multiples import peer_multiples
from erp_engine.peer_inputs import INSTANT_TAGS, Fact, annual_fundamentals

FY24 = date(2024, 12, 31)
FY23 = date(2023, 12, 31)
START24 = date(2024, 1, 1)
START23 = date(2023, 1, 1)
FILED24 = date(2025, 2, 14)
FILED23 = date(2024, 2, 15)


def fy(
    tag: str,
    value: str,
    end: date = FY24,
    start: date = START24,
    filed: date = FILED24,
    form: str = "10-K",
) -> Fact:
    if tag in INSTANT_TAGS:
        start = None  # SEC reports balance-sheet instants without a period start
    return Fact(
        tag=tag, value=Decimal(value), period_start=start, period_end=end, form=form, filed=filed
    )


def full_set() -> list[Fact]:
    return [
        fy("Revenues", "1000"),
        fy("OperatingIncomeLoss", "200"),
        fy("DepreciationDepletionAndAmortization", "50"),
        fy("DebtCurrent", "30"),
        fy("LongTermDebtNoncurrent", "270"),
        fy("CashAndCashEquivalentsAtCarryingValue", "100"),
        fy("WeightedAverageNumberOfDilutedSharesOutstanding", "100"),
        fy("EarningsPerShareDiluted", "2.00"),
    ]


def test_full_inputs_give_multiples_with_source_and_as_of():
    f, reasons = annual_fundamentals("ACME", full_set(), Decimal("50"), "2025-03-01")
    assert f.ltm_revenue == Decimal("1000")
    assert f.ltm_ebitda == Decimal("250")  # 200 + 50
    assert f.total_debt == Decimal("300")  # 30 + 270
    assert f.cash == Decimal("100")
    assert f.diluted_shares == Decimal("100")
    assert f.ltm_eps == Decimal("2.00")
    assert "fiscal year end 2024-12-31" in f.source
    assert f.as_of == "2025-03-01"  # price date is newer than the filing
    assert all(v is None for v in reasons.values())

    m = peer_multiples(f)
    # market cap 50 x 100 = 5000; EV = 5000 + 300 - 100 = 5200
    assert m["EV/Sales"].value == Decimal("5.20")
    assert m["EV/EBITDA"].value == Decimal("20.80")
    assert m["P/E"].value == Decimal("25.00")


def test_missing_depreciation_makes_ebitda_missing_not_zero():
    facts = [x for x in full_set() if x.tag != "DepreciationDepletionAndAmortization"]
    f, reasons = annual_fundamentals("ACME", facts, Decimal("50"), None)
    assert f.ltm_ebitda is None
    assert "depreciation" in (reasons["ltm_ebitda"] or "")
    assert peer_multiples(f)["EV/EBITDA"].value is None


def test_missing_noncurrent_debt_makes_total_debt_missing():
    facts = [x for x in full_set() if x.tag != "LongTermDebtNoncurrent"]
    f, reasons = annual_fundamentals("ACME", facts, Decimal("50"), None)
    assert f.total_debt is None
    assert reasons["total_debt"] is not None


def test_only_full_year_10k_facts_are_used():
    facts = [
        # a 10-Q quarter must not count as annual revenue
        fy("Revenues", "250", start=date(2024, 10, 1), end=date(2024, 12, 31), form="10-Q"),
        # a 10-K 3-month period (e.g. a transition stub) is not a full year
        fy("OperatingIncomeLoss", "9", start=date(2024, 10, 1)),
    ]
    f, reasons = annual_fundamentals("ACME", facts, None, None)
    assert f.ltm_revenue is None
    assert f.ltm_ebitda is None
    assert reasons["ltm_revenue"] == "revenue: not in the 10-K facts"


def test_latest_fiscal_year_wins_over_older():
    facts = full_set() + [
        fy("Revenues", "900", end=FY23, start=START23, filed=FILED23),
    ]
    f, _ = annual_fundamentals("ACME", facts, None, None)
    assert f.ltm_revenue == Decimal("1000")
    assert "2023-12-31" not in f.source


def test_conflicting_values_for_same_period_are_missing():
    facts = full_set() + [fy("Revenues", "1010", filed=date(2025, 3, 1))]
    f, reasons = annual_fundamentals("ACME", facts, None, None)
    assert f.ltm_revenue is None
    assert "conflicting" in (reasons["ltm_revenue"] or "")


def test_preferred_tag_is_tried_before_fallback():
    facts = full_set() + [fy("SalesRevenueNet", "777")]
    f, _ = annual_fundamentals("ACME", facts, None, None)
    assert f.ltm_revenue == Decimal("1000")  # "Revenues" comes first


def test_fallback_tag_used_when_preferred_absent():
    facts = [x for x in full_set() if x.tag != "Revenues"] + [
        fy("RevenueFromContractWithCustomerExcludingAssessedTax", "640")
    ]
    f, _ = annual_fundamentals("ACME", facts, None, None)
    assert f.ltm_revenue == Decimal("640")


def test_no_price_is_reported_and_no_market_multiples():
    f, reasons = annual_fundamentals("ACME", full_set(), None, None)
    assert reasons["price"] == "no price on file"
    m = peer_multiples(f)
    assert m["P/E"].value is None
    assert m["EV/Sales"].value is None


def test_empty_facts_give_all_missing_and_no_as_of():
    f, reasons = annual_fundamentals("ACME", [], None, None)
    assert f.as_of is None
    assert f.ltm_revenue is None
    assert f.total_debt is None and f.cash is None and f.diluted_shares is None
    assert all(reason is not None for reason in reasons.values())


def test_instant_tags_accept_period_start_none_but_flows_do_not():
    facts = full_set()
    assert all(f.period_start is None for f in facts if f.tag in INSTANT_TAGS)
    f, _ = annual_fundamentals("ACME", facts, Decimal("50"), "2025-03-01")
    assert f.cash == Decimal("100")
    assert f.total_debt == Decimal("300")
    flow = Fact(
        tag="Revenues",
        value=Decimal("1"),
        period_start=None,
        period_end=FY24,
        form="10-K",
        filed=FILED24,
    )
    f2, _ = annual_fundamentals("ACME", [flow], None, None)
    assert f2.ltm_revenue is None
