"""AI drafts: list, detail, approve, reject (#156; docs/spec/07-ai-framework.md).

AI writes drafts only (D22). Nothing changes until Adrian approves a draft. Approval
runs the ordinary write path once, in one transaction with the draft's status change,
so it is idempotent per draft id: a second approve returns the stored result and
writes nothing. POSTs carry the write token like every non-GET ``/api`` route
(``app.api.auth``).

Proposal JSON (``ai.drafts.proposal``), by kind:

- ``trade_proposal``: ``{"trade": <TradeIn fields>}``
- ``watchlist_change``: ``{"instrument_id": int, "action": "add"|"remove",
  "note"?, "tags"?}``
- ``order_level_change``: ``{"order_id": int, "take_profit"?: str|null,
  "stop_loss"?: str|null}`` (paper levels only; no broker order is sent)
- ``rationale`` (text) sits beside these. ``tool_calls`` entries are
  ``{"tool", "args", "result", "at"}``.

Rows written by approval carry ``draft_id`` in their integrity-log ``reason``
(``draft:<id>``) and ``actor="ai_draft"``. The post-check is computed on read:
figures in a narrative with no matching number in the referenced tool results.
"""

from __future__ import annotations

import datetime as dt
import os
import re
from decimal import Decimal, InvalidOperation
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.db.models_ops import Draft
from app.api.db.models_pf import Order, WatchlistItem
from app.api.db.models_ref import Instrument
from app.api.deps import SessionDep, iso, money, not_found
from app.api.integrity import log_change
from app.api.routers.trades import TradeIn, book_trade
from app.api.routers.wl import WatchIn, _clean_tags
from app.api.val import ok_val, unavailable_val

router = APIRouter(prefix="/api/ai", tags=["ai"])

_ON = {"1", "true", "yes", "on"}
KINDS = ("narrative", "trade_proposal", "watchlist_change", "order_level_change")
STATUSES = ("draft", "applied", "rejected", "approved")


def runner_enabled() -> bool:
    return os.environ.get("AI_RUNNER_ENABLED", "0").strip().lower() in _ON


# --------------------------------------------------------------- post-check
# Only figures that look like figures are checked: they carry a decimal point, a
# thousands comma, a % or a $. Bare integers (years, dates, counts) are not.
_FIGURE = re.compile(r"[$]?\d[\d,]*\.\d+%?|[$]?\d{1,3}(?:,\d{3})+%?|\d+%|[$]\d+")
_NUM = re.compile(r"-?\d[\d,]*\.?\d*")


def _dec(token: str) -> Decimal | None:
    try:
        return Decimal(token.replace(",", "").rstrip("."))
    except InvalidOperation:
        return None


def _numbers_in(value: Any) -> list[Decimal]:
    out: list[Decimal] = []
    if isinstance(value, bool) or value is None:
        return out
    if isinstance(value, int | float | Decimal):
        out.append(Decimal(str(value)))
    elif isinstance(value, str):
        out += [d for t in _NUM.findall(value) if (d := _dec(t)) is not None]
    elif isinstance(value, dict):
        for v in value.values():
            out += _numbers_in(v)
    elif isinstance(value, list):
        for v in value:
            out += _numbers_in(v)
    return out


def unmatched_figures(body: str, tool_calls: list[Any]) -> list[str]:
    """Figures in ``body`` with no matching number in any tool result.

    A figure matches when a tool-result number equals it, or equals it once rounded
    to the figure's own number of decimals. This is string matching, not financial
    maths, and it never produces a number.
    """
    pool: list[Decimal] = []
    for call in tool_calls:
        if isinstance(call, dict):
            pool += _numbers_in(call.get("result"))
    seen: list[str] = []
    for m in _FIGURE.finditer(body):
        token = m.group(0)
        num = _dec(token.strip("$%"))
        if num is None or token in seen:
            continue
        places = max(-num.as_tuple().exponent, 0)  # type: ignore[operator]
        q = Decimal(1).scaleb(-places)
        if not any(p == num or p.quantize(q) == num for p in pool):
            seen.append(token)
    return seen


def post_check(d: Draft) -> tuple[str, list[str]]:
    if d.kind != "narrative":
        return "ok", []
    bad = unmatched_figures(d.body or "", d.tool_calls or [])
    return ("unmatched figures" if bad else "ok"), bad


# ------------------------------------------------------------------ outputs
class DraftRow(BaseModel):
    id: int
    created_at: str
    kind: str
    subject: str
    status: str
    post_check: str
    model: str


class DraftsBody(BaseModel):
    rows: list[DraftRow]
    runner_enabled: bool


class DiffRow(BaseModel):
    field: str
    current: str | None
    proposed: str | None


class ToolRef(BaseModel):
    tool: str
    args: Any = None
    at: str | None = None


class DraftOut(BaseModel):
    id: int
    kind: str
    subject: str
    body: str | None = None
    diff: list[DiffRow] | None = None
    rationale: str | None = None
    tool_refs: list[ToolRef]
    post_check: str
    unmatched: list[str]
    model: str
    created_at: str
    status: str
    decided_at: str | None = None


class AppliedRow(BaseModel):
    table: str
    id: int


class ApproveIn(BaseModel):
    edits: dict[str, Any] | None = None


class ApproveOut(BaseModel):
    applied_rows: list[AppliedRow]


def _row(d: Draft) -> DraftRow:
    return DraftRow(
        id=d.id,
        created_at=iso(d.created_at) or "",
        kind=d.kind,
        subject=d.subject,
        status=d.status,
        post_check=post_check(d)[0],
        model=d.model,
    )


def _s(v: Any) -> str | None:
    return None if v is None else str(v)


def _diff(session, d: Draft) -> list[DiffRow] | None:
    p = d.proposal or {}
    if d.kind == "trade_proposal":
        t = p.get("trade") or {}
        return [DiffRow(field=k, current=None, proposed=_s(v)) for k, v in t.items()]
    if d.kind == "watchlist_change":
        iid = p.get("instrument_id")
        inst = session.get(Instrument, iid) if iid is not None else None
        sym = (inst.display_symbol if inst is not None else None) or str(iid)
        watched = iid is not None and session.get(WatchlistItem, iid) is not None
        sign = "+" if p.get("action", "add") == "add" else "-"
        return [
            DiffRow(
                field="Watchlist",
                current=sym if watched else None,
                proposed=f"{sign} {sym}",
            )
        ]
    if d.kind == "order_level_change":
        o = session.get(Order, p.get("order_id")) if p.get("order_id") else None
        rows = []
        for field, label in (("take_profit", "TP"), ("stop_loss", "SL")):
            if field in p:
                cur = money(getattr(o, field)) if o is not None else None
                rows.append(DiffRow(field=label, current=cur, proposed=_s(p[field])))
        return rows
    return None


def _detail(session, d: Draft) -> DraftOut:
    check, bad = post_check(d)
    p = d.proposal or {}
    refs = [
        ToolRef(tool=str(c.get("tool", "")), args=c.get("args"), at=c.get("at"))
        for c in (d.tool_calls or [])
        if isinstance(c, dict)
    ]
    narrative = d.kind == "narrative"
    return DraftOut(
        id=d.id,
        kind=d.kind,
        subject=d.subject,
        body=d.body if narrative else None,
        diff=None if narrative else _diff(session, d),
        rationale=p.get("rationale") or (None if narrative else d.body) or None,
        tool_refs=refs,
        post_check=check,
        unmatched=bad,
        model=d.model,
        created_at=iso(d.created_at) or "",
        status=d.status,
        decided_at=iso(d.decided_at),
    )


# ------------------------------------------------------------------- routes
@router.get("/drafts")
def drafts(
    session: SessionDep,
    status: str | None = Query(None),
    kind: str | None = Query(None),
    limit: int = Query(49, ge=1, le=200),
    subject: str | None = Query(None),
    latest: int | None = Query(None),
):
    if latest is not None or subject is not None:
        # VAL's narrative lookup (#146). Kept honest: no runner, no draft.
        if not runner_enabled():
            return unavailable_val(
                "AI runner disabled (AI_RUNNER_ENABLED=0): drafts stay off "
                "until it is switched on (D22)"
            )
        return _latest_narrative(session, subject, kind)
    if status and status != "all" and status not in STATUSES:
        raise HTTPException(422, {"code": "bad_status", "detail": status})
    if kind and kind not in KINDS:
        raise HTTPException(422, {"code": "bad_kind", "detail": kind})
    q = select(Draft).order_by(Draft.created_at.desc(), Draft.id.desc()).limit(limit)
    if status and status != "all":
        q = q.where(Draft.status == status)
    if kind:
        q = q.where(Draft.kind == kind)
    rows = [_row(d) for d in session.scalars(q)]
    return DraftsBody(rows=rows, runner_enabled=runner_enabled())


def _latest_narrative(session, subject: str | None, kind: str | None):
    q = select(Draft).where(Draft.kind == (kind or "narrative"))
    if subject is not None:
        inst = None
        if subject.isdigit():
            inst = session.get(Instrument, int(subject))
        subj = (inst.display_symbol if inst is not None else None) or subject
        q = q.where(Draft.subject == subj)
    d = session.scalars(q.order_by(Draft.created_at.desc()).limit(1)).first()
    if d is None:
        raise not_found("draft")
    check, _ = post_check(d)
    return ok_val(
        {
            "text": d.body,
            "model": d.model,
            "created_at": iso(d.created_at),
            "approved_at": iso(d.decided_at) if d.status == "applied" else None,
            "check_failed": check != "ok",
        },
        source="ai.drafts",
        as_of=iso(d.created_at),
    )


@router.get("/drafts/{draft_id}", response_model=DraftOut)
def draft_detail(draft_id: int, session: SessionDep) -> DraftOut:
    d = session.get(Draft, draft_id)
    if d is None:
        raise not_found(f"draft {draft_id}")
    return _detail(session, d)


def _bad(detail: str, code: int = 422) -> HTTPException:
    return HTTPException(code, {"code": "bad_draft", "detail": detail})


def _apply(session, d: Draft, edits: dict[str, Any] | None) -> list[AppliedRow]:
    p = dict(d.proposal or {})
    reason = f"draft:{d.id}"
    try:
        if d.kind == "narrative":
            return []
        if d.kind == "trade_proposal":
            fields = {**(p.get("trade") or {}), **(edits or {})}
            trade, _ = book_trade(
                session, TradeIn(**fields), actor="ai_draft", reason=reason
            )
            return [AppliedRow(table="pf.trades", id=trade.id)]
        if d.kind == "watchlist_change":
            f = {**p, **(edits or {})}
            iid = f.get("instrument_id")
            if iid is None or session.get(Instrument, iid) is None:
                raise not_found(f"instrument {iid}")
            existing = session.get(WatchlistItem, iid)
            if f.get("action", "add") == "remove":
                if existing is None:
                    raise _bad("not on the watchlist", 409)
                log_change(
                    session, actor="ai_draft", action="watchlist.remove",
                    entity="watchlist", entity_id=iid,
                    before={"instrument_id": iid}, after=None, reason=reason,
                )  # fmt: skip
                session.delete(existing)
            else:
                if existing is not None:
                    raise _bad("already watched", 409)
                w = WatchIn(
                    instrument_id=iid, note=f.get("note"), tags=f.get("tags") or []
                )
                session.add(
                    WatchlistItem(
                        instrument_id=iid, note=w.note, tags=_clean_tags(w.tags)
                    )
                )
                session.flush()
                log_change(
                    session, actor="ai_draft", action="watchlist.add",
                    entity="watchlist", entity_id=iid, before=None,
                    after={"instrument_id": iid, "note": w.note}, reason=reason,
                )  # fmt: skip
            return [AppliedRow(table="pf.watchlist", id=iid)]
        if d.kind == "order_level_change":
            f = {**p, **(edits or {})}
            o = session.get(Order, f.get("order_id"), with_for_update=True)
            if o is None:
                raise not_found(f"order {f.get('order_id')}")
            if o.status != "active":
                raise _bad(f"order is {o.status}", 409)
            if o.level_basis != "price":
                raise _bad("only price-basis orders can be changed by a draft", 422)
            before = {
                "take_profit": money(o.take_profit),
                "stop_loss": money(o.stop_loss),
            }
            pairs = (("take_profit", "tp_price"), ("stop_loss", "sl_price"))
            for field, price in pairs:
                if field in f:
                    v = None if f[field] is None else Decimal(str(f[field]))
                    setattr(o, field, v)
                    setattr(o, price, v)
            session.flush()
            log_change(
                session, actor="ai_draft", action="order.levels", entity="order",
                entity_id=o.id, before=before,
                after={
                    "take_profit": money(o.take_profit),
                    "stop_loss": money(o.stop_loss),
                },
                reason=reason,
            )  # fmt: skip
            return [AppliedRow(table="pf.orders", id=o.id)]
    except (ValidationError, InvalidOperation, TypeError) as exc:
        session.rollback()
        raise _bad(str(exc)[:300]) from exc
    raise _bad(f"unknown kind {d.kind}")


@router.post("/drafts/{draft_id}/approve", response_model=ApproveOut)
def approve(draft_id: int, session: SessionDep, body: ApproveIn | None = None):
    d = session.scalars(
        select(Draft).where(Draft.id == draft_id).with_for_update()
    ).first()
    if d is None:
        raise not_found(f"draft {draft_id}")
    if d.status == "applied":
        # Idempotent: return what the first approval wrote; write nothing.
        rows = (d.proposal or {}).get("applied_rows", [])
        return ApproveOut(applied_rows=[AppliedRow(**r) for r in rows])
    if d.status != "draft":
        raise HTTPException(409, {"code": "not_pending", "detail": d.status})
    applied = _apply(session, d, body.edits if body else None)
    d.proposal = {
        **(d.proposal or {}),
        "applied_rows": [r.model_dump() for r in applied],
    }
    d.status = "applied"
    d.decided_at = dt.datetime.now(dt.UTC)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(
            409, {"code": "constraint", "detail": str(exc.orig)[:300]}
        ) from exc
    return ApproveOut(applied_rows=applied)


@router.post("/drafts/{draft_id}/reject")
def reject(draft_id: int, session: SessionDep) -> dict:
    d = session.scalars(
        select(Draft).where(Draft.id == draft_id).with_for_update()
    ).first()
    if d is None:
        raise not_found(f"draft {draft_id}")
    if d.status == "applied":
        raise HTTPException(409, {"code": "already_applied", "detail": "applied"})
    if d.status == "draft":
        d.status = "rejected"
        d.decided_at = dt.datetime.now(dt.UTC)
        session.commit()
    return {"status": "ok", "draft_status": d.status}
