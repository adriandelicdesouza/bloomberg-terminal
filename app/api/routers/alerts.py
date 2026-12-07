"""Alert routes for the ALRT page (#151, docs/spec/frontend/pages/ALRT.md).

Reads and writes ``notify.rules`` and ``notify.events``. Writes are behind the same
token and LAN rules as every non-GET ``/api`` route (app.api.auth). Outbound stays
off: ``delivered`` reads ``paused`` while ``NOTIFY_OUTBOUND_ENABLED`` is not ``1``.
"""

from __future__ import annotations

import datetime as dt
import os
from decimal import Decimal, InvalidOperation
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, update

from app.api.db.models_ops import Event, Rule
from app.api.deps import SessionDep, iso, not_found
from app.notify.core import outbound_enabled
from app.notify.rules.threshold import CONDITIONS

router = APIRouter(prefix="/api/alerts", tags=["alerts"])

EVENT_LIMIT = 49  # rows 11-59 on the page
RULE_LIMIT = 29  # rows 61-89 on the page

CONDITION_LABEL = {
    "above": "price above",
    "below": "price below",
    "change_pct_above": "% change above",
}


class RuleIn(BaseModel):
    instrument: str = Field(min_length=1, max_length=40)
    condition: Literal["above", "below", "change_pct_above"]
    threshold: str = Field(min_length=1, max_length=40)


def _threshold(text: str) -> Decimal:
    try:
        value = Decimal(text)
    except (InvalidOperation, ValueError) as exc:
        raise HTTPException(422, {"code": "bad_threshold", "detail": text}) from exc
    if not value.is_finite() or value < 0:
        raise HTTPException(422, {"code": "bad_threshold", "detail": text})
    return value


def _event_json(e: Event) -> dict:
    payload = dict(e.payload or {})
    return {
        "id": e.id,
        "fired_at": iso(e.ts),
        "kind": payload.get("kind", "threshold"),
        "display_name": payload.get("display_name") or payload.get("target"),
        "message": payload.get("message") or payload.get("text"),
        "delivered": "dashboard" if outbound_enabled(os.environ) else "paused",
        "acked_at": iso(e.acked_at),
    }


def _rule_json(r: Rule) -> dict:
    cond = dict(r.condition or {})
    key, raw = next(iter(cond.items())) if cond else (None, None)
    return {
        "id": r.id,
        "instrument": r.target,
        "condition": key,
        "condition_label": CONDITION_LABEL.get(key, key),
        "threshold": raw,
        "status": "active" if r.enabled else "paused",
        "created_at": iso(r.created_at),
    }


@router.get("/events")
def list_events(session: SessionDep, ack: bool | None = None) -> dict:
    stmt = select(Event).order_by(Event.ts.desc(), Event.id.desc())
    if ack is False:
        stmt = stmt.where(Event.acknowledged.is_(False))
    rows = session.scalars(stmt.limit(EVENT_LIMIT)).all()
    return {
        "rows": [_event_json(e) for e in rows],
        "outbound_enabled": outbound_enabled(os.environ),
    }


@router.post("/events/{event_id}/ack")
def ack_event(event_id: int, session: SessionDep) -> dict:
    event = session.get(Event, event_id)
    if event is None:
        raise not_found(f"alert event {event_id}")
    event.acknowledged = True
    event.acked_at = dt.datetime.now(dt.UTC)
    session.commit()
    session.refresh(event)
    return {"status": "ok", "event": _event_json(event)}


@router.get("/rules")
def list_rules(session: SessionDep) -> dict:
    rows = session.scalars(
        select(Rule).where(Rule.kind == "threshold").order_by(Rule.id).limit(RULE_LIMIT)
    ).all()
    return {"rows": [_rule_json(r) for r in rows]}


@router.post("/rules", status_code=201)
def create_rule_route(body: RuleIn, session: SessionDep) -> dict:
    if body.condition not in CONDITIONS:
        raise HTTPException(422, {"code": "bad_condition", "detail": body.condition})
    value = _threshold(body.threshold)
    rule = Rule(
        kind="threshold",
        target=body.instrument.strip().upper(),
        condition={body.condition: str(value)},
        enabled=True,
    )
    session.add(rule)
    session.commit()
    session.refresh(rule)
    return {"status": "ok", "rule": _rule_json(rule)}


@router.delete("/rules/{rule_id}")
def delete_rule(rule_id: int, session: SessionDep) -> dict:
    rule = session.get(Rule, rule_id)
    if rule is None:
        raise not_found(f"alert rule {rule_id}")
    # Events keep their history; they only lose the link to the deleted rule.
    session.execute(update(Event).where(Event.rule_id == rule_id).values(rule_id=None))
    session.delete(rule)
    session.commit()
    return {"status": "ok", "deleted": rule_id}
