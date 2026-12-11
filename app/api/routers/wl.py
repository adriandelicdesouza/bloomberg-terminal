"""Watchlist routes (#112, legacy watchlist contract on Postgres).

A watchlist entry is one instrument with an optional note and free tags. The
table is ``pf.watchlist``, keyed by ``instrument_id``. Writes are behind the
same token, LAN and rejection rules as every non-GET ``/api`` route (app.api.auth).
"""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.db.models_market import PriceDaily
from app.api.db.models_pf import WatchlistItem
from app.api.db.models_ref import Instrument
from app.api.deps import SessionDep, iso, not_found

router = APIRouter(prefix="/api/wl", tags=["watchlist"])


class WatchIn(BaseModel):
    instrument_id: int
    note: str | None = Field(default=None, max_length=500)
    tags: list[str] = Field(default_factory=list, max_length=20)


class TagsIn(BaseModel):
    tags: list[str] = Field(max_length=20)


def _json(w: WatchlistItem, symbol: str | None = None, name: str | None = None) -> dict:
    return {
        "instrument_id": w.instrument_id,
        "display_symbol": symbol,
        "name": name,
        "note": w.note,
        "tags": list(w.tags or []),
        "added_at": iso(w.added_at),
    }


def _instrument_names(session, ids: list[int]) -> dict[int, tuple[str, str]]:
    """Ticker and company name for each id, so lists show securities by name."""
    if not ids:
        return {}
    rows = session.scalars(select(Instrument).where(Instrument.id.in_(ids))).all()
    return {i.id: (i.display_symbol, i.name) for i in rows}


def _clean_tags(tags: list[str]) -> list[str]:
    out: list[str] = []
    for t in tags:
        t = t.strip().lower()
        if t and t not in out:
            out.append(t)
    return out


@router.get("")
def list_watchlist(session: SessionDep) -> dict:
    rows = session.scalars(
        select(WatchlistItem).order_by(
            WatchlistItem.added_at, WatchlistItem.instrument_id
        )
    ).all()
    names = _instrument_names(session, [w.instrument_id for w in rows])
    return {
        "status": "ok",
        "items": [
            {
                **_json(w, *names.get(w.instrument_id, (None, None))),
                **_quote(session, w.instrument_id),
            }
            for w in rows
        ],
    }


def _quote(session, instrument_id: int) -> dict:
    """Last close, day change and the last 20 closes, from stored daily prices.

    A security with no stored close says so; nothing is filled in.
    """
    bars = session.execute(
        select(PriceDaily.trade_date, PriceDaily.close, PriceDaily.source)
        .where(PriceDaily.instrument_id == instrument_id)
        .order_by(PriceDaily.trade_date.desc())
        .limit(21)
    ).all()
    if not bars:
        return {
            "last": None,
            "day_pct": None,
            "as_of": None,
            "source": None,
            "closes": [],
        }
    last = bars[0]
    day_pct = None
    if len(bars) > 1 and bars[1].close:
        day_pct = format(
            ((last.close / bars[1].close - 1) * 100).quantize(Decimal("0.01")), "f"
        )
    closes = [format(b.close, "f") for b in reversed(bars[:20])]
    return {
        "last": format(last.close, "f"),
        "day_pct": day_pct,
        "as_of": iso(last.trade_date),
        "source": last.source,
        "closes": closes,
    }


@router.post("", status_code=201)
def add_watch(body: WatchIn, session: SessionDep) -> dict:
    if session.get(Instrument, body.instrument_id) is None:
        raise not_found(f"instrument {body.instrument_id}")
    if session.get(WatchlistItem, body.instrument_id) is not None:
        raise HTTPException(409, {"code": "exists", "detail": "already watched"})
    item = WatchlistItem(
        instrument_id=body.instrument_id,
        note=body.note,
        tags=_clean_tags(body.tags),
    )
    session.add(item)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(
            409, {"code": "constraint", "detail": str(exc.orig)[:300]}
        ) from exc
    session.refresh(item)
    return {"status": "ok", "item": _json(item)}


@router.put("/{instrument_id}/tags")
def set_tags(instrument_id: int, body: TagsIn, session: SessionDep) -> dict:
    item = session.get(WatchlistItem, instrument_id)
    if item is None:
        raise not_found(f"watchlist {instrument_id}")
    item.tags = _clean_tags(body.tags)
    session.commit()
    session.refresh(item)
    return {"status": "ok", "item": _json(item)}


@router.delete("/{instrument_id}")
def remove_watch(instrument_id: int, session: SessionDep) -> dict:
    item = session.get(WatchlistItem, instrument_id)
    if item is None:
        raise not_found(f"watchlist {instrument_id}")
    session.delete(item)
    session.commit()
    return {"status": "ok", "deleted": instrument_id}
