"""CIK resolution for equities: stored identifier first, then the SEC ticker list.

A CIK found in SEC's company_tickers.json is stored as a ``cik`` identifier with
``source="sec_edgar"`` and the retrieval time, so later reads need no network call.
Only equities are looked up; every failure returns a reason instead of a guess.
"""

from __future__ import annotations

import datetime as dt

from platform_data.adapters.sec import SecProvider, load_user_agent, validate_user_agent
from platform_data.provider import ProviderError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.db.models_ref import Instrument, InstrumentIdentifier

SEC_SOURCE = "sec_edgar"


def stored_cik(
    session: Session, instrument_id: int
) -> tuple[str | None, dt.datetime | None]:
    """(value, retrieved_at) of the current cik identifier, or (None, None)."""
    row = session.execute(
        select(InstrumentIdentifier.value, InstrumentIdentifier.retrieved_at)
        .where(
            InstrumentIdentifier.instrument_id == instrument_id,
            InstrumentIdentifier.scheme == "cik",
            InstrumentIdentifier.valid_to.is_(None),
        )
        .order_by(InstrumentIdentifier.valid_from.desc())
        .limit(1)
    ).first()
    return (row[0], row[1]) if row else (None, None)


def resolve_cik(
    session: Session, instrument: Instrument
) -> tuple[str | None, str | None]:
    """(zero-padded cik, problem). Looks the ticker up in SEC's list when not stored."""
    cik, _ = stored_cik(session, instrument.id)
    if cik is not None:
        return cik.zfill(10), None
    if instrument.kind != "equity":
        return None, "CIK lookup applies to equities only"
    try:
        user_agent = load_user_agent()
        validate_user_agent(user_agent)
        tickers = SecProvider(user_agent=user_agent).company_tickers()
    except ProviderError as exc:
        return None, f"SEC ticker list unavailable: {exc.message}"
    symbol = instrument.display_symbol.upper()
    found = tickers.get(symbol) or tickers.get(symbol.replace(".", "-"))
    if found is None:
        return None, f"{instrument.display_symbol} is not in the SEC ticker list"
    instrument_id = instrument.id
    session.add(
        InstrumentIdentifier(
            instrument_id=instrument_id,
            scheme="cik",
            value=found,
            valid_from=dt.datetime.now(dt.UTC).date(),
            valid_to=None,
            source=SEC_SOURCE,
            retrieved_at=dt.datetime.now(dt.UTC),
        )
    )
    try:
        session.commit()
    except IntegrityError:
        # A concurrent request stored the same CIK first (two panels load one new
        # ticker at once). Keep theirs and answer with it, not a 500.
        session.rollback()
        cik, _ = stored_cik(session, instrument_id)
        if cik is None:
            return None, "CIK could not be stored; try again"
        return cik.zfill(10), None
    return found.zfill(10), None
