"""GET /api/news: stored headlines for the NEWS page (#151). Read-only.

Shape per docs/spec/frontend/pages/NEWS.md: rows, sources_status, as_of. Headlines are
stored by the news_refresh job, never fetched here. With nothing stored the answer is
unavailable with its reason. A filter that matches nothing is an empty list. Each row
keeps its feed, source and link. Tickers are not stored yet, so rows carry none.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Literal

from fastapi import APIRouter, Query
from sqlalchemy import func, or_, select

from app.api.db.models_source import NewsHeadline
from app.api.deps import SessionDep, iso

router = APIRouter(prefix="/api/news", tags=["news"])

NONE_STORED = "no headlines stored yet; the news_refresh job has not stored any"
FEED = {"gdelt": "GDELT", "rss": "RSS"}
SINCE = {
    "24h": dt.timedelta(hours=24),
    "7d": dt.timedelta(days=7),
    "30d": dt.timedelta(days=30),
}


@router.get("")
def news(
    session: SessionDep,
    q: str | None = Query(default=None, max_length=120),
    instrument: str | None = Query(default=None, max_length=20),
    source: Literal["gdelt", "rss"] | None = None,
    since: Literal["24h", "7d", "30d"] | None = None,
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    if session.scalar(select(NewsHeadline.id).limit(1)) is None:
        return {
            "status": "unavailable",
            "reason": NONE_STORED,
            "rows": [],
            "as_of": None,
        }
    stmt = select(NewsHeadline).order_by(
        NewsHeadline.published.desc(), NewsHeadline.id.desc()
    )
    if q and q.strip():
        needle = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(NewsHeadline.query.ilike(needle), NewsHeadline.title.ilike(needle))
        )
    if instrument and instrument.strip():
        sym = instrument.strip().upper()
        stmt = stmt.where(
            or_(NewsHeadline.query == sym, NewsHeadline.title.ilike(f"%{sym}%"))
        )
    if source:
        stmt = stmt.where(NewsHeadline.provider == source)
    if since:
        stmt = stmt.where(
            NewsHeadline.published >= dt.datetime.now(dt.UTC) - SINCE[since]
        )
    rows = session.scalars(stmt.limit(limit)).all()
    status = session.execute(
        select(NewsHeadline.provider, func.max(NewsHeadline.retrieved_at)).group_by(
            NewsHeadline.provider
        )
    ).all()
    return {
        "status": "ok",
        "rows": [
            {
                "published_at": iso(r.published),
                "title": r.title,
                "link": r.link,
                "source_name": r.source,
                "feed": FEED.get(r.provider, r.provider),
                "tickers": [],
            }
            for r in rows
        ],
        "sources_status": {
            FEED.get(p, p): {"last_retrieved_at": iso(t)} for p, t in status
        },
        "as_of": iso(max((t for _, t in status), default=None)) if status else None,
    }
