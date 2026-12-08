"""Instrument reference routes (#112).

Each stored instrument keeps the ``source`` that supplied it. A POST must name
one. Nothing is guessed: unknown fields stay null.
"""

from __future__ import annotations

import datetime as dt
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.cik import SEC_SOURCE, resolve_cik, stored_cik
from app.api.db.models_market import QuoteSnapshot
from app.api.db.models_ref import Exchange, Instrument
from app.api.deps import SessionDep, iso, money, not_found
from app.api.val import Val, ok_val, unavailable_val

router = APIRouter(prefix="/api/instruments", tags=["instruments"])


class InstrumentIn(BaseModel):
    kind: Literal["equity", "etf", "option", "bond", "fx_pair", "cash"]
    display_symbol: str = Field(min_length=1)
    name: str = Field(min_length=1)
    native_currency: str = Field(default="USD", min_length=3, max_length=3)
    exchange_id: int | None = None
    source: str = Field(min_length=1, description="where this record came from")


def _json(i: Instrument) -> dict:
    return {
        "id": i.id,
        "kind": i.kind,
        "display_symbol": i.display_symbol,
        "name": i.name,
        "native_currency": i.native_currency,
        "exchange_id": i.exchange_id,
        "is_active": i.is_active,
        "source": i.source,
        "retrieved_at": iso(i.retrieved_at),
    }


@router.get("")
def list_instruments(
    session: SessionDep, q: str | None = None, limit: int = 200
) -> dict:
    stmt = select(Instrument).order_by(Instrument.display_symbol, Instrument.id)
    if q:
        stmt = stmt.where(Instrument.display_symbol.ilike(f"%{q}%"))
    rows = session.scalars(stmt.limit(min(max(limit, 1), 1000))).all()
    return {"status": "ok", "items": [_json(i) for i in rows]}


class ResolveMatch(BaseModel):
    id: int
    ticker: str
    exchange: str | None
    name: str
    kind: str


class ResolveResponse(BaseModel):
    status: Literal["ok"] = "ok"
    matches: list[ResolveMatch]


class Quote(BaseModel):
    instrument_id: int
    last: str | None
    bid: str | None
    ask: str | None
    bid_size: str | None
    ask_size: str | None
    venue: str | None
    currency: str
    source: str


def _resolve_rows(session, q: str, exch: str | None) -> list[ResolveMatch]:
    stmt = (
        select(Instrument, Exchange.mic)
        .outerjoin(Exchange, Instrument.exchange_id == Exchange.id)
        .where(func.upper(Instrument.display_symbol) == q.strip().upper())
        .order_by(Instrument.id)
    )
    if exch:
        stmt = stmt.where(Exchange.mic == exch.strip().upper())
    return [
        ResolveMatch(
            id=inst.id,
            ticker=inst.display_symbol,
            exchange=mic,
            name=inst.name,
            kind=inst.kind,
        )
        for inst, mic in session.execute(stmt.limit(50)).all()
    ]


@router.get("/resolve", response_model=ResolveResponse)
def resolve_instrument(
    session: SessionDep,
    q: str = Query(min_length=1, max_length=40),
    exch: str | None = Query(default=None, max_length=8),
) -> ResolveResponse:
    """Exact ticker match, optionally narrowed by exchange MIC. No match is an
    empty list; several matches are all returned so the caller can choose.

    With no stored match and no exchange filter, a ticker that Yahoo can price
    is added once, with its name, currency and source, and returned. A ticker
    Yahoo cannot price stays unmatched.
    """
    matches = _resolve_rows(session, q, exch)
    if not matches and not exch:
        added = _add_from_yahoo(session, q)
        if added is not None:
            matches = [added]
    return ResolveResponse(matches=matches)


def _add_from_yahoo(session, q: str) -> ResolveMatch | None:
    from platform_data.adapters.yahoo_quote import SOURCE, lookup_security

    found = lookup_security(q)
    if found is None:
        return None
    inst = Instrument(
        kind="equity",
        display_symbol=found.symbol,
        name=found.name,
        native_currency=found.currency or "USD",
        exchange_id=None,
        source=SOURCE,
    )
    session.add(inst)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        return None
    session.refresh(inst)
    return ResolveMatch(
        id=inst.id,
        ticker=inst.display_symbol,
        exchange=None,
        name=inst.name,
        kind=inst.kind,
    )


QUOTE_MAX_AGE = dt.timedelta(minutes=20)


def _is_stale(snap: QuoteSnapshot) -> bool:
    ts = snap.ts if snap.ts.tzinfo else snap.ts.replace(tzinfo=dt.UTC)
    return dt.datetime.now(dt.UTC) - ts > QUOTE_MAX_AGE


def _fill_quote(session, inst: Instrument) -> QuoteSnapshot | None:
    """Fetch a delayed Yahoo quote for ``inst`` and store it. Failure stores nothing."""
    from platform_data.adapters.yahoo_quote import SOURCE, fetch_quote

    q = fetch_quote(inst.display_symbol)
    if q is None or q.last is None:
        return None
    currency = (q.currency or inst.native_currency or "USD")[:3]
    row = QuoteSnapshot(
        instrument_id=inst.id,
        ts=q.fetched_at,
        last=q.last,
        bid=None,
        ask=None,
        bid_size=None,
        ask_size=None,
        venue=None,
        currency=currency,
        source=SOURCE,
    )
    session.add(row)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        return None
    return row


@router.get("/{ref}/quote", response_model=Val[Quote])
def instrument_quote(ref: str, session: SessionDep) -> dict:
    """Latest stored quote snapshot. There is no approved real-time source
    yet (#74), so with no snapshot the answer is unavailable, not zero.

    ``ref`` is an instrument id, or a ticker that must match one instrument.
    """
    if ref.isdigit():
        inst = session.get(Instrument, int(ref))
        if inst is None:
            raise not_found(f"instrument {ref}")
    else:
        matches = _resolve_rows(session, ref, None)
        if not matches:
            return unavailable_val(f"No security found for {ref}")
        if len(matches) > 1:
            return unavailable_val(f"Ambiguous {ref}: choose an exchange")
        inst = session.get(Instrument, matches[0].id)
    snap = session.scalars(
        select(QuoteSnapshot)
        .where(QuoteSnapshot.instrument_id == inst.id)
        .order_by(QuoteSnapshot.ts.desc(), QuoteSnapshot.id.desc())
        .limit(1)
    ).first()
    if snap is None or _is_stale(snap):
        fetched = _fill_quote(session, inst)
        if fetched is not None:
            snap = fetched
    if snap is None:
        return unavailable_val(
            "no quote stored for this instrument "
            "(source unavailable or symbol not found)"
        )
    value = Quote(
        instrument_id=inst.id,
        last=money(snap.last),
        bid=money(snap.bid),
        ask=money(snap.ask),
        bid_size=money(snap.bid_size),
        ask_size=money(snap.ask_size),
        venue=snap.venue,
        currency=snap.currency,
        source=snap.source,
    )
    return ok_val(value.model_dump(), snap.source, iso(snap.ts))


def _cik_val(session: Session, inst: Instrument) -> dict:
    cik, problem = resolve_cik(session, inst)
    if cik is None:
        return unavailable_val(problem or "no CIK available")
    _, retrieved = stored_cik(session, inst.id)
    as_of = iso(retrieved) if retrieved else None
    return ok_val(cik, SEC_SOURCE, as_of)


@router.get("/{instrument_id}")
def get_instrument(instrument_id: int, session: SessionDep) -> dict:
    inst = session.get(Instrument, instrument_id)
    if inst is None:
        raise not_found(f"instrument {instrument_id}")
    item = _json(inst)
    # DES reads this as a Val: value.cik and value.provider_symbols are Vals.
    # ``item`` stays for existing callers.
    value = {
        **item,
        "ticker": ok_val(inst.display_symbol, inst.source, item["retrieved_at"]),
        "cik": _cik_val(session, inst),
        "figi": unavailable_val("no OpenFIGI mapping stored yet"),
        "composite_figi": unavailable_val("no OpenFIGI mapping stored yet"),
        "security_type": ok_val(inst.kind, inst.source, item["retrieved_at"]),
        "provider_symbols": {
            "yfinance": ok_val(inst.display_symbol, inst.source, item["retrieved_at"])
        },
    }
    return {
        "status": "ok",
        "item": item,
        "value": value,
        "source": inst.source,
        "as_of": item["retrieved_at"],
        "reason": None,
    }


@router.get("/{instrument_id}/profile", response_model=Val[dict])
def instrument_profile(instrument_id: int, session: SessionDep) -> dict:
    """Company profile for the DES page, from Yahoo (yfinance) for now.

    Each field is a Val of its own: a field Yahoo does not return is unavailable,
    never guessed. The SEC submissions source (CIK, business address) is not wired
    yet, so those stay unavailable.
    """
    from platform_data.adapters.yahoo_quote import SOURCE, lookup_profile

    inst = session.get(Instrument, instrument_id)
    if inst is None:
        raise not_found(f"instrument {instrument_id}")
    as_of = iso(dt.datetime.now(dt.UTC))
    raw = lookup_profile(inst.display_symbol) or {}
    fields = (
        "sector",
        "industry",
        "exchange",
        "fiscal_year_end",
        "employees",
        "description",
        "website",
    )
    value: dict[str, dict] = {
        "name": ok_val(inst.name, inst.source, iso(inst.retrieved_at)),
        "currency": ok_val(inst.native_currency, inst.source, iso(inst.retrieved_at)),
    }
    for field in fields:
        if field in raw:
            value[field] = ok_val(raw[field], SOURCE, as_of)
        else:
            value[field] = unavailable_val(f"not returned by {SOURCE}")
    if "currency" in raw:
        value["currency"] = ok_val(raw["currency"], SOURCE, as_of)
    return ok_val(value, SOURCE, as_of)


@router.get("/{instrument_id}/locations", response_model=Val[dict])
def instrument_locations(instrument_id: int, session: SessionDep) -> dict:
    """Company locations come from the GIS service (#355). Until it is
    configured the answer is unavailable."""
    if session.get(Instrument, instrument_id) is None:
        raise not_found(f"instrument {instrument_id}")
    return unavailable_val("GIS unavailable: locations source not configured (#355)")


@router.post("", status_code=201)
def create_instrument(body: InstrumentIn, session: SessionDep) -> dict:
    inst = Instrument(
        kind=body.kind,
        display_symbol=body.display_symbol,
        name=body.name,
        native_currency=body.native_currency.upper(),
        exchange_id=body.exchange_id,
        source=body.source,
    )
    session.add(inst)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(
            409, {"code": "constraint", "detail": str(exc.orig)[:300]}
        ) from exc
    session.refresh(inst)
    return {"status": "ok", "item": _json(inst)}
