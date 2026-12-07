"""Prediction-market read routes (#112, spec 03 `econ.pred_*`).

Prices are the venue's yes price, never a real-time quote. Each row carries its
source and retrieval time.
"""

from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import select

from app.api.db.models_econ import PredMarket, PredPrice
from app.api.deps import SessionDep, iso, money, not_found, unavailable

router = APIRouter(prefix="/api/pred", tags=["pred"])


@router.get("/markets")
def markets(session: SessionDep, linked_code: str | None = None) -> dict:
    stmt = select(PredMarket).order_by(PredMarket.id)
    if linked_code:
        stmt = stmt.where(PredMarket.linked_code == linked_code)
    rows = session.scalars(stmt).all()
    if not rows:
        return unavailable("no prediction markets stored")
    return {
        "status": "ok",
        "items": [
            {
                "id": m.id,
                "venue": m.venue,
                "market_id": m.market_id,
                "event": m.event,
                "title": m.title,
                "close_time": iso(m.close_time),
                "linked_code": m.linked_code,
                "source": m.source,
            }
            for m in rows
        ],
    }


@router.get("/markets/{market_id}/prices")
def prices(market_id: int, session: SessionDep, limit: int = 500) -> dict:
    if session.get(PredMarket, market_id) is None:
        raise not_found(f"prediction market {market_id}")
    rows = session.scalars(
        select(PredPrice)
        .where(PredPrice.market_id == market_id)
        .order_by(PredPrice.ts.desc(), PredPrice.id.desc())
        .limit(min(max(limit, 1), 5000))
    ).all()
    if not rows:
        return unavailable("no stored prices for this market")
    return {
        "status": "ok",
        "items": [
            {
                "ts": iso(p.ts),
                "yes_price": money(p.yes_price),
                "volume": money(p.volume),
                "open_interest": money(p.open_interest),
                "source": p.source,
            }
            for p in rows
        ],
    }
