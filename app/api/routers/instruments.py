"""Instrument reference routes (#112).

Each stored instrument keeps the ``source`` that supplied it. A POST must name
one. Nothing is guessed: unknown fields stay null.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.db.models_ref import Instrument
from app.api.deps import SessionDep, iso, not_found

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


@router.get("/{instrument_id}")
def get_instrument(instrument_id: int, session: SessionDep) -> dict:
    inst = session.get(Instrument, instrument_id)
    if inst is None:
        raise not_found(f"instrument {instrument_id}")
    return {"status": "ok", "item": _json(inst)}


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
