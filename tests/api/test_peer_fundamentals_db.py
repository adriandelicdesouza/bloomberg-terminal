"""Peer fundamentals read from the database (#719, PR 2 of 3).

Needs PF_TEST_DATABASE_URL (a disposable Postgres 17). The shared ``session_factory``
fixture resets the schema. Each test builds its own rows.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

from app.api.db.models_market import PriceDaily
from app.api.db.models_ref import Instrument, InstrumentIdentifier
from app.api.db.models_source import Filing, ReportedFact
from app.api.valuation.peer_fundamentals import load_peer_inputs

FY_END = dt.date(2024, 12, 31)
FY_START = dt.date(2024, 1, 1)
FILED = dt.date(2025, 2, 14)


def _instrument(s, symbol: str, cik: str | None) -> Instrument:
    inst = Instrument(
        kind="equity",
        display_symbol=symbol,
        name=f"{symbol} test",
        native_currency="USD",
        source="test",
    )
    s.add(inst)
    s.flush()
    if cik is not None:
        s.add(
            InstrumentIdentifier(
                instrument_id=inst.id,
                scheme="cik",
                value=cik,
                valid_from=dt.date(2000, 1, 1),
                source="test",
            )
        )
    return inst


def _filing(
    s, accession: str, cik: str, form: str = "10-K", filed: dt.date = FILED
) -> Filing:
    f = Filing(
        cik=f"{int(cik):010d}",
        accession=accession,
        form=form,
        filed_date=filed,
        period_end=FY_END,
        url="https://www.sec.gov/test",
        source="test",
    )
    s.add(f)
    s.flush()
    return f


_INSTANT = {
    "DebtCurrent",
    "LongTermDebtNoncurrent",
    "CashAndCashEquivalentsAtCarryingValue",
}


def _fact(s, filing: Filing, tag: str, unit: str, value: str, **kw) -> None:
    if tag in _INSTANT:
        kw.setdefault("period_start", None)
    s.add(
        ReportedFact(
            filing_id=filing.id,
            taxonomy="us-gaap",
            tag=tag,
            unit=unit,
            period_start=kw.pop("period_start", FY_START),
            period_end=kw.pop("period_end", FY_END),
            fiscal_year=2024,
            fiscal_period="FY",
            value=Decimal(value),
            decimals=-6,
            dimension=kw.pop("dimension", None),
            source="test",
        )
    )


def _full_filing(s, cik: str, accession: str) -> Filing:
    f = _filing(s, accession, cik)
    _fact(s, f, "Revenues", "USD", "1000000000")
    _fact(s, f, "OperatingIncomeLoss", "USD", "200000000")
    _fact(s, f, "DepreciationDepletionAndAmortization", "USD", "50000000")
    _fact(s, f, "DebtCurrent", "USD", "30000000")
    _fact(s, f, "LongTermDebtNoncurrent", "USD", "270000000")
    _fact(s, f, "CashAndCashEquivalentsAtCarryingValue", "USD", "100000000")
    _fact(
        s, f, "WeightedAverageNumberOfDilutedSharesOutstanding", "shares", "100000000"
    )
    _fact(s, f, "EarningsPerShareDiluted", "USD/shares", "2.00")
    return f


def test_full_peer_inputs_from_stored_facts(session_factory):
    s = session_factory()
    try:
        inst = _instrument(s, "PEER1", "1000001")
        _full_filing(s, "1000001", "0001000001-25-000001")
        s.add(
            PriceDaily(
                instrument_id=inst.id,
                trade_date=dt.date(2025, 3, 3),
                close=Decimal("50"),
                currency="USD",
                source="test-prices",
            )
        )
        s.commit()

        peer = load_peer_inputs(s, inst)
        f = peer.fundamentals
        assert f.ltm_revenue == Decimal("1000000000")
        assert f.ltm_ebitda == Decimal("250000000")
        assert f.total_debt == Decimal("300000000")
        assert f.diluted_shares == Decimal("100000000")
        assert f.price == Decimal("50")
        assert f.as_of == "2025-03-03"
        assert "fiscal year end 2024-12-31" in f.source
        assert all(reason is None for reason in peer.reasons.values())
    finally:
        s.rollback()
        s.close()


def test_no_cik_is_unavailable_with_reason(session_factory):
    s = session_factory()
    try:
        inst = _instrument(s, "NOCIK", None)
        s.commit()
        peer = load_peer_inputs(s, inst)
        assert peer.fundamentals.ltm_revenue is None
        assert "no CIK" in peer.reasons["cik"]
    finally:
        s.rollback()
        s.close()


def test_restated_or_dimensional_facts_are_ignored(session_factory):
    s = session_factory()
    try:
        inst = _instrument(s, "DIM1", "1000002")
        f = _filing(s, "0001000002-25-000002", "1000002")
        # a segment fact must not count as the company's total revenue
        _fact(s, f, "Revenues", "USD", "600000000", dimension="us-gaap:SegmentAxis=x")
        s.commit()
        peer = load_peer_inputs(s, inst)
        assert peer.fundamentals.ltm_revenue is None
    finally:
        s.rollback()
        s.close()


def test_price_in_other_currency_is_not_used(session_factory):
    s = session_factory()
    try:
        inst = _instrument(s, "FX1", "1000003")
        _full_filing(s, "1000003", "0001000003-25-000003")
        s.add(
            PriceDaily(
                instrument_id=inst.id,
                trade_date=dt.date(2025, 3, 3),
                close=Decimal("45"),
                currency="EUR",
                source="test-prices",
            )
        )
        s.commit()
        peer = load_peer_inputs(s, inst)
        assert peer.fundamentals.price is None
        assert "currency" in (peer.reasons["price"] or "")
    finally:
        s.rollback()
        s.close()
