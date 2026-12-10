"""GET /api/news: stored headlines for the NEWS page (#151). Read-only.

Headlines are stored by the news_refresh job, never fetched here. With nothing stored
the answer is unavailable with its reason; a filter that matches nothing is an empty
list. Each item carries its provider, source, link and retrieval time.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.api.db.models_source import NewsHeadline
from app.api.deps import SessionDep, iso

router = APIRouter(prefix="/api/news", tags=["news"])

NONE_STORED = "no headlines stored yet; the news_refresh job has not stored any"


@router.get("")
def news(
    session: SessionDep,
    query: str | None = Query(default=None, max_length=120),
    source: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    if session.scalar(select(NewsHeadline.id).limit(1)) is None:
        return {"status": "unavailable", "reason": NONE_STORED, "items": []}
    stmt = select(NewsHeadline).order_by(
        NewsHeadline.published.desc(), NewsHeadline.id.desc()
    )
    if query:
        stmt = stmt.where(NewsHeadline.query == query.strip())
    if source:
        stmt = stmt.where(NewsHeadline.source == source.strip())
    rows = session.scalars(stmt.limit(limit)).all()
    return {
        "status": "ok",
        "items": [
            {
                "id": r.id,
                "title": r.title,
                "link": r.link,
                "published": iso(r.published),
                "retrieved_at": iso(r.retrieved_at),
                "provider": r.provider,
                "source": r.source,
                "query": r.query,
            }
            for r in rows
        ],
    }
