"""Economic series read routes (#112, spec 03 `econ`).

Each observation keeps its vintage (realtime start) and source. A series with
no stored observations is ``unavailable``.
"""

from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import select

from app.api.db.models_econ import Observation, Series
from app.api.deps import SessionDep, iso, money, not_found, unavailable

router = APIRouter(prefix="/api/econ", tags=["econ"])


@router.get("/series")
def list_series(session: SessionDep) -> dict:
    rows = session.scalars(select(Series).order_by(Series.id)).all()
    return {
        "status": "ok",
        "items": [
            {
                "id": s.id,
                "title": s.title,
                "frequency": s.frequency,
                "units": s.units,
                "seasonal_adjustment": s.seasonal_adjustment,
                "source": s.source,
            }
            for s in rows
        ],
    }


@router.get("/series/{series_id}/observations")
def observations(series_id: str, session: SessionDep, limit: int = 500) -> dict:
    if session.get(Series, series_id) is None:
        raise not_found(f"series {series_id}")
    rows = session.scalars(
        select(Observation)
        .where(Observation.series_id == series_id)
        .order_by(Observation.obs_date.desc(), Observation.id.desc())
        .limit(min(max(limit, 1), 5000))
    ).all()
    if not rows:
        return unavailable(f"no stored observations for {series_id}")
    return {
        "status": "ok",
        "series_id": series_id,
        "items": [
            {
                "obs_date": iso(r.obs_date),
                "value": money(r.value),
                "vintage": iso(r.vintage),
                "source": r.source,
                "retrieved_at": iso(r.retrieved_at),
            }
            for r in rows
        ],
    }
