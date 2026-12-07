"""Mark routes (#112, spec 03 `market.marks`).

A mark is a value for one instrument on one date, with its method
(quote, model or manual). POST requires a source, and a duplicate
(instrument, date, method) is a conflict.
"""

from __future__ import annotations

import datetime as dt
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.db.models_market import Mark
from app.api.deps import DecimalStr, SessionDep, dec, iso, money

router = APIRouter(prefix="/api/marks", tags=["marks"])


class MarkIn(BaseModel):
    instrument_id: int
    mark_date: dt.date
    value: DecimalStr
    currency: str = Field(min_length=3, max_length=3)
    method: Literal["quote", "model_bsm", "model_crr", "model_bond", "manual"]
    quote_acceptance: str | None = None
    model_inputs_hash: str | None = None
    recorded_by: str | None = None
    source: str = Field(min_length=1)


def _json(m: Mark) -> dict:
    return {
        "id": m.id,
        "instrument_id": m.instrument_id,
        "mark_date": iso(m.mark_date),
        "value": money(m.value),
        "currency": m.currency,
        "method": m.method,
        "quote_acceptance": m.quote_acceptance,
        "model_inputs_hash": m.model_inputs_hash,
        "recorded_by": m.recorded_by,
        "source": m.source,
        "retrieved_at": iso(m.retrieved_at),
    }


@router.get("")
def list_marks(session: SessionDep, instrument_id: int, limit: int = 200) -> dict:
    rows = session.scalars(
        select(Mark)
        .where(Mark.instrument_id == instrument_id)
        .order_by(Mark.mark_date.desc(), Mark.id.desc())
        .limit(min(max(limit, 1), 1000))
    ).all()
    if not rows:
        return {
            "status": "unavailable",
            "reason": "no marks for this instrument",
            "items": [],
        }
    return {"status": "ok", "items": [_json(m) for m in rows]}


@router.post("", status_code=201)
def create_mark(body: MarkIn, session: SessionDep) -> dict:
    if dec(body.value) < 0:
        raise HTTPException(
            422, {"code": "bad_value", "detail": "mark value must be >= 0"}
        )
    mark = Mark(
        instrument_id=body.instrument_id,
        mark_date=body.mark_date,
        value=dec(body.value),
        currency=body.currency.upper(),
        method=body.method,
        quote_acceptance=body.quote_acceptance,
        model_inputs_hash=body.model_inputs_hash,
        recorded_by=body.recorded_by,
        source=body.source,
    )
    session.add(mark)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(
            409, {"code": "constraint", "detail": str(exc.orig)[:300]}
        ) from exc
    session.refresh(mark)
    return {"status": "ok", "item": _json(mark)}
