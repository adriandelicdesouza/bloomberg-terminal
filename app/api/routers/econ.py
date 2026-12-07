"""Economic series read routes (#112, spec 03 `econ`).

Each observation keeps its vintage (realtime start) and source. A series with
no stored observations is ``unavailable``.
"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import func, select

from app.api.db.models_econ import Observation, Series
from app.api.deps import SessionDep, iso, money, not_found, unavailable

router = APIRouter(prefix="/api/econ", tags=["econ"])


class DashboardGroup(BaseModel):
    key: str
    label: str
    series_ids: list[str]


class DashboardsBody(BaseModel):
    status: str
    reason: str | None = None
    groups: list[DashboardGroup]


class SeriesInfoBody(BaseModel):
    series_id: str
    title: str
    units: str
    frequency: str
    seasonal_adjustment: str | None
    source: str
    last_updated: str | None
    notes: str | None
    # Display format and chart hint are not stored yet: null until the economics
    # layer (#77) records them. Never guessed here.
    format: str | None = None
    chart_hint: str | None = None


class VintagesBody(BaseModel):
    status: str
    reason: str | None = None
    series_id: str
    vintages: list[str]


_NO_GROUPS = "no dashboard groups defined (economics layer #77 not stored)"


@router.get("/dashboards", response_model=DashboardsBody)
def dashboards() -> dict:
    # Dashboard group membership is not stored anywhere yet. Returning an
    # invented grouping would be fabricated structure, so the list is unavailable.
    return {"status": "unavailable", "reason": _NO_GROUPS, "groups": []}


@router.get("/dashboards/{group}", response_model=dict)
def dashboard(group: str) -> dict:
    return {
        "status": "unavailable",
        "reason": _NO_GROUPS,
        "group": group,
        "rows": [],
    }


@router.get("/series/{series_id}", response_model=SeriesInfoBody)
def series_info(series_id: str, session: SessionDep) -> dict:
    s = session.get(Series, series_id)
    if s is None:
        raise not_found(f"series {series_id}")
    last = session.scalar(
        select(func.max(Observation.retrieved_at)).where(
            Observation.series_id == series_id
        )
    )
    return {
        "series_id": s.id,
        "title": s.title,
        "units": s.units,
        "frequency": s.frequency,
        "seasonal_adjustment": s.seasonal_adjustment,
        "source": s.source,
        "last_updated": iso(last),
        "notes": s.notes,
    }


@router.get("/series/{series_id}/vintages", response_model=VintagesBody)
def vintages(series_id: str, session: SessionDep) -> dict:
    if session.get(Series, series_id) is None:
        raise not_found(f"series {series_id}")
    rows = session.scalars(
        select(Observation.vintage)
        .where(Observation.series_id == series_id)
        .distinct()
        .order_by(Observation.vintage)
    ).all()
    if not rows:
        return {
            "status": "unavailable",
            "reason": f"no stored vintages for {series_id}",
            "series_id": series_id,
            "vintages": [],
        }
    return {
        "status": "ok",
        "series_id": series_id,
        "vintages": [iso(v) for v in rows],
    }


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
