"""Peer fundamentals from stored SEC facts and the latest close (issue #719, PR 2 of 3).

Reads only what the database already holds: the instrument's CIK, its 10-K facts in
``source.reported_facts`` (no dimensional facts), and the latest close in
``market.prices_daily``. The maths is ``erp_engine.peer_inputs`` in Decimal. No HTTP.

A peer with no CIK, no 10-K facts, or no price in its own currency gets the reason
for each missing input, never a zero.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from erp_engine.multiples import Fundamentals
from erp_engine.peer_inputs import (
    CASH,
    DEBT_CURRENT,
    DEBT_NONCURRENT,
    DEPRECIATION,
    DILUTED_EPS,
    DILUTED_SHARES,
    OPERATING_INCOME,
    REVENUE,
    Fact,
    annual_fundamentals,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.db.models_market import PriceDaily
from app.api.db.models_ref import Instrument, InstrumentIdentifier
from app.api.db.models_source import Filing, ReportedFact

SOURCE_LABEL = "SEC 10-K annual facts"

# The unit each concept must be reported in. Shares and EPS are not USD amounts.
UNIT_FOR_TAG: dict[str, str] = {
    **{
        tag: "USD"
        for group in (
            REVENUE,
            OPERATING_INCOME,
            DEPRECIATION,
            DEBT_CURRENT,
            DEBT_NONCURRENT,
            CASH,
        )
        for tag in group
    },
    **{tag: "shares" for tag in DILUTED_SHARES},
    **{tag: "USD/shares" for tag in DILUTED_EPS},
}


@dataclass(frozen=True, slots=True)
class PeerInputs:
    fundamentals: Fundamentals
    reasons: dict[str, str | None]


def cik10(session: Session, instrument_id: int) -> str | None:
    """The CIK, zero-padded to ten digits as ``source.filings`` stores it."""
    raw = session.execute(
        select(InstrumentIdentifier.value)
        .where(
            InstrumentIdentifier.instrument_id == instrument_id,
            InstrumentIdentifier.scheme == "cik",
        )
        .order_by(InstrumentIdentifier.valid_from.desc())
        .limit(1)
    ).scalar_one_or_none()
    if raw is None or not raw.strip().isdigit():
        return None
    return f"{int(raw):010d}"


def annual_facts(session: Session, cik: str) -> list[Fact]:
    """Dimension-free 10-K facts for the peer concepts, in their own unit."""
    rows = session.execute(
        select(
            ReportedFact.tag,
            ReportedFact.unit,
            ReportedFact.value,
            ReportedFact.period_start,
            ReportedFact.period_end,
            Filing.form,
            Filing.filed_date,
        )
        .join(Filing, ReportedFact.filing_id == Filing.id)
        .where(
            Filing.cik == cik,
            Filing.form == "10-K",
            ReportedFact.taxonomy == "us-gaap",
            ReportedFact.dimension.is_(None),
            ReportedFact.tag.in_(list(UNIT_FOR_TAG)),
        )
    ).all()
    facts: list[Fact] = []
    for tag, unit, value, start, end, form, filed in rows:
        if unit != UNIT_FOR_TAG[tag]:
            continue
        facts.append(
            Fact(
                tag=tag,
                value=value,
                period_start=start,
                period_end=end,
                form=form,
                filed=filed,
            )
        )
    return facts


def latest_close(
    session: Session, inst: Instrument
) -> tuple[Any, str | None, str | None]:
    """Latest close in the instrument's own currency. Returns (price, as_of, reason)."""
    row = session.execute(
        select(PriceDaily.close, PriceDaily.trade_date, PriceDaily.currency)
        .where(PriceDaily.instrument_id == inst.id)
        .order_by(PriceDaily.trade_date.desc())
        .limit(1)
    ).first()
    if row is None:
        return None, None, "no price on file"
    close, day, currency = row
    if currency != inst.native_currency:
        return None, None, "price currency differs from the instrument's currency"
    return close, day.isoformat(), None


def load_peer_inputs(session: Session, inst: Instrument) -> PeerInputs:
    """Inputs for one instrument, with the reason for each missing one."""
    cik = cik10(session, inst.id)
    if cik is None:
        fundamentals, reasons = annual_fundamentals(inst.display_symbol, [], None, None)
        reasons = {**reasons, "cik": "no CIK on file (SEC facts need one)"}
        return PeerInputs(_labelled(fundamentals, SOURCE_LABEL + ", no CIK"), reasons)
    price, price_as_of, price_reason = latest_close(session, inst)
    fundamentals, reasons = annual_fundamentals(
        inst.display_symbol, annual_facts(session, cik), price, price_as_of
    )
    if price_reason is not None:
        reasons = {**reasons, "price": price_reason}
    return PeerInputs(fundamentals, reasons)


def _labelled(f: Fundamentals, source: str) -> Fundamentals:
    return Fundamentals(
        ticker=f.ticker,
        price=f.price,
        diluted_shares=f.diluted_shares,
        total_debt=f.total_debt,
        cash=f.cash,
        ltm_revenue=f.ltm_revenue,
        ltm_ebitda=f.ltm_ebitda,
        ltm_eps=f.ltm_eps,
        source=source,
        as_of=f.as_of,
    )
