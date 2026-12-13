"""Economic series read routes (#112, spec 03 `econ`).

Each observation keeps its vintage (realtime start) and source. A series with
no stored observations is ``unavailable``.
"""

from __future__ import annotations

import datetime as dt

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import func, select

from app.api.db.models_econ import Observation, Series
from app.api.deps import SessionDep, iso, money, not_found, unavailable
from app.api.val_str import missing, ok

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


# Dashboard groups for the ECO tabs (spec ECO.md, decision D7a). The series lists
# and display formats are a proposal in code, so they are reviewable in one place.
# A format is a display choice: ratePct for policy and yield rates, pct for
# percent changes and rates of unemployment, count for counts, price for index
# and level values. Each series must exist in platform_data.economics.SERIES_SEED.
GROUPS: tuple[tuple[str, str, tuple[tuple[str, str], ...]], ...] = (
    (
        "inflation",
        "Inflation",
        (
            ("FRED:CPIAUCSL", "price"),
            ("FRED:PCEPILFE", "price"),
            ("FRED:T10YIE", "ratePct"),
        ),
    ),
    (
        "labour",
        "Labour",
        (
            ("FRED:UNRATE", "pct"),
            ("FRED:PAYEMS", "count"),
            ("FRED:ICSA", "count"),
        ),
    ),
    (
        "growth",
        "Growth",
        (
            ("FRED:A191RL1Q225SBEA", "pct"),
            ("FRED:INDPRO", "price"),
            ("FRED:UMCSENT", "price"),
            ("FRED:RSXFS", "count"),
        ),
    ),
    ("energy", "Energy", (("FRED:DCOILWTICO", "price"),)),
    ("canada", "Canada", (("BOC:V39079", "ratePct"),)),
    (
        "markets",
        "Markets",
        (
            ("FRED:DGS2", "ratePct"),
            ("FRED:DGS10", "ratePct"),
            ("FRED:T10Y2Y", "ratePct"),
            ("FRED:BAMLH0A0HYM2", "ratePct"),
            ("FRED:VIXCLS", "price"),
            ("FRED:DTWEXBGS", "price"),
        ),
    ),
)

_FREQ_CODE = {
    "Daily": "D",
    "Weekly": "W",
    "Monthly": "M",
    "Quarterly": "Q",
    "Annual": "A",
    "D": "D",
    "W": "W",
    "M": "M",
    "Q": "Q",
    "A": "A",
}
_SPARK_POINTS = 24


def _group(key: str) -> tuple[str, tuple[tuple[str, str], ...]] | None:
    for k, label, members in GROUPS:
        if k == key:
            return label, members
    return None


def _period(obs_date: dt.date, freq: str) -> str:
    if freq in ("M", "Q"):
        return obs_date.strftime("%Y-%m")
    if freq == "A":
        return obs_date.strftime("%Y")
    return obs_date.isoformat()


def _indicator_row(session, series_id: str, fmt: str) -> dict:
    s = session.get(Series, series_id)
    if s is None:
        return {
            "series_id": series_id,
            "title": series_id,
            "format": fmt,
            "last": missing(f"{series_id} is not in the registry"),
            "prev": missing("not in the registry"),
            "chg": missing("not in the registry"),
            "period": None,
            "released_at": None,
            "frequency": None,
            "source": None,
            "spark": [],
        }
    freq = _FREQ_CODE.get(s.frequency, s.frequency)
    rows = session.scalars(
        select(Observation)
        .where(Observation.series_id == series_id, Observation.value.is_not(None))
        .order_by(Observation.obs_date.desc(), Observation.vintage.desc())
        .limit(400)
    ).all()
    # One value per observation date: the latest vintage, as the rows are ordered.
    seen: set[dt.date] = set()
    points: list[Observation] = []
    for r in rows:
        if r.obs_date not in seen:
            seen.add(r.obs_date)
            points.append(r)
    base = {
        "series_id": s.id,
        "title": s.title,
        "format": fmt,
        "frequency": freq,
        "source": s.source,
    }
    if not points:
        return {
            **base,
            "last": missing(f"no stored observations for {series_id}", s.source),
            "prev": missing("no prior observation"),
            "chg": missing("no prior observation"),
            "period": None,
            "released_at": None,
            "spark": [],
        }
    last = points[0]
    prev = points[1] if len(points) > 1 else None
    chg = (
        missing("no prior observation", s.source)
        if prev is None
        else ok(format(last.value - prev.value, "f"), s.source, iso(last.retrieved_at))
    )
    spark = [
        [r.obs_date.isoformat(), format(r.value, "f")]
        for r in reversed(points[:_SPARK_POINTS])
    ]
    return {
        **base,
        "last": ok(format(last.value, "f"), s.source, iso(last.retrieved_at)),
        "prev": (
            missing("no prior observation", s.source)
            if prev is None
            else ok(format(prev.value, "f"), s.source, iso(prev.retrieved_at))
        ),
        "chg": chg,
        "period": _period(last.obs_date, freq),
        "released_at": iso(last.retrieved_at),
        "spark": spark,
    }


def resolve_series(session, series_id: str) -> Series | None:
    """The registry row for an ID. A bare FRED ID matches its FRED: row (#600).

    The registry holds the prefixed ID. The bare form is only an alias.
    """
    s = session.get(Series, series_id)
    if s is None and ":" not in series_id:
        s = session.get(Series, f"FRED:{series_id}")
    return s


def latest_per_date(rows: list) -> list:
    """One observation per date: the first row seen for each date (#600).

    Rows arrive newest first, so the first row for a date is the latest vintage.
    """
    seen: set = set()
    out = []
    for r in rows:
        if r.obs_date in seen:
            continue
        seen.add(r.obs_date)
        out.append(r)
    return out


@router.get("/dashboards", response_model=DashboardsBody)
def dashboards() -> dict:
    return {
        "status": "ok",
        "reason": None,
        "groups": [
            {"key": k, "label": label, "series_ids": [sid for sid, _ in members]}
            for k, label, members in GROUPS
        ],
    }


@router.get("/dashboards/{group}", response_model=dict)
def dashboard(group: str, session: SessionDep) -> dict:
    found = _group(group)
    if found is None:
        raise not_found(f"dashboard group {group}")
    label, members = found
    rows = [_indicator_row(session, sid, fmt) for sid, fmt in members]
    if not any(r["last"].status == "ok" for r in rows):
        return {
            "status": "unavailable",
            "reason": f"no stored observations for the {label} group",
            "group": group,
            "label": label,
            "rows": [],
        }
    return {"status": "ok", "group": group, "label": label, "rows": rows}


@router.get("/series/{series_id}", response_model=SeriesInfoBody)
def series_info(series_id: str, session: SessionDep) -> dict:
    s = resolve_series(session, series_id)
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
    if resolve_series(session, series_id) is None:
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
    if resolve_series(session, series_id) is None:
        raise not_found(f"series {series_id}")
    rows = latest_per_date(
        session.scalars(
            select(Observation)
            .where(Observation.series_id == series_id)
            .order_by(Observation.obs_date.desc(), Observation.id.desc())
            .limit(min(max(limit, 1), 5000))
        ).all()
    )
    if not rows:
        return unavailable(f"no stored observations for {series_id}")
    # The page reads `points` as [date, Val] pairs, oldest first.
    # `items` stays for other callers.
    points = [
        [
            iso(r.obs_date),
            ok(money(r.value), r.source, iso(r.retrieved_at))
            if r.value is not None
            else missing("no value stored", r.source, iso(r.retrieved_at)),
        ]
        for r in reversed(rows)
    ]
    return {
        "status": "ok",
        "series_id": series_id,
        "points": points,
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
