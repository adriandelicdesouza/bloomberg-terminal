"""GIS proxy routes (#184, over #110): thin reads of ``packages/geo``.

The GIS service is external. These routes never call it directly: every call
goes through ``platform_geo.GeoClient``. A GIS failure returns HTTP 503 with
``{"status": "unavailable", "reason": ...}`` so the page can show
"GIS unavailable" and substitute nothing. Payloads pass through unchanged.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse, Response
from platform_geo import GeoClient, GeoConfigError, GeoSettings, GeoUnavailable
from pydantic import BaseModel

router = APIRouter(prefix="/api/geo", tags=["geo"])


class GeoUnavailableBody(BaseModel):
    status: str = "unavailable"
    reason: str
    route: str
    kind: str
    http_status: int | None = None


def get_geo(request: Request) -> GeoClient:
    """One client per app, built from GEO_* env on first use.

    Tests inject ``app.state.geo_client``.
    """
    client = getattr(request.app.state, "geo_client", None)
    if client is None:
        try:
            settings = GeoSettings.from_env()
        except GeoConfigError:
            # A bad GEO_* value is reported as not_configured, never as data.
            settings = GeoSettings(base_url=None)
        client = GeoClient(settings)
        request.app.state.geo_client = client
    return client


_DEP = Depends(get_geo)


def _reply(result: Any) -> Any:
    if isinstance(result, GeoUnavailable):
        body = GeoUnavailableBody(
            reason=f"GIS unavailable: {result.kind}",
            route=result.route,
            kind=result.kind,
            http_status=result.status,
        )
        return JSONResponse(status_code=503, content=body.model_dump())
    return result


def _bbox(raw: str | None) -> list[float] | None:
    if not raw:
        return None
    parts = raw.split(",")
    if len(parts) != 4:
        raise ValueError("bbox needs four values")
    return [float(p) for p in parts]


@router.get("/health", response_model=dict)
def health(geo: GeoClient = _DEP) -> Any:
    return _reply(geo.health())


@router.get("/layers", response_model=dict)
def layers(geo: GeoClient = _DEP) -> Any:
    return _reply(geo.layers())


@router.get("/tiles/{level}/{z}/{x}/{y}.mvt", response_model=None)
def tile(
    level: str,
    z: int,
    x: int,
    y: int,
    geo: GeoClient = _DEP,
    indicator: str | None = None,
    period: dt.date | None = None,
) -> Any:
    result = geo.tile(level, z, x, y, indicator=indicator, period=period)
    if isinstance(result, GeoUnavailable):
        return _reply(result)
    if result == b"":
        return Response(status_code=204)
    return Response(content=result, media_type="application/vnd.mapbox-vector-tile")


@router.get("/breaks/{level}/{indicator}", response_model=dict)
def breaks(
    level: str,
    indicator: str,
    geo: GeoClient = _DEP,
    period: dt.date | None = None,
) -> Any:
    return _reply(geo.breaks(level, indicator, period=period))


@router.get("/periods/{level}/{indicator}", response_model=dict)
def periods(level: str, indicator: str, geo: GeoClient = _DEP) -> Any:
    return _reply(geo.periods(level, indicator))


@router.get("/feature/{level}/{geoid}", response_model=dict)
def feature(
    level: str, geoid: str, geo: GeoClient = _DEP, period: dt.date | None = None
) -> Any:
    return _reply(geo.feature(level, geoid, period=period))


@router.get("/series/{level}/{geoid}/{indicator}", response_model=dict)
def series(level: str, geoid: str, indicator: str, geo: GeoClient = _DEP) -> Any:
    return _reply(geo.series(level, geoid, indicator))


@router.get("/news/{level}/{geoid}", response_model=dict)
def news(
    level: str,
    geoid: str,
    geo: GeoClient = _DEP,
    topic: str | None = None,
    limit: int = Query(25, ge=1, le=200),
) -> Any:
    return _reply(geo.news(level, geoid, topic=topic, limit=limit))


@router.get("/search", response_model=dict)
def search(text: str = Query(..., min_length=1), geo: GeoClient = _DEP) -> Any:
    return _reply(geo.search(text))


@router.get("/live-events", response_model=dict)
def live_events(
    geo: GeoClient = _DEP,
    bbox: str | None = None,
    types: str | None = None,
    active: bool = True,
    since: dt.datetime | None = None,
    limit: int = Query(5000, ge=1, le=5000),
) -> Any:
    try:
        box = _bbox(bbox)
    except ValueError as exc:
        return JSONResponse(status_code=422, content={"detail": str(exc)})
    type_list = [t for t in types.split(",") if t] if types else None
    return _reply(
        geo.live_events(
            bbox=box, types=type_list, active=active, since=since, limit=limit
        )
    )


@router.get("/live-events/status", response_model=dict)
def live_events_status(geo: GeoClient = _DEP) -> Any:
    return _reply(geo.live_events_status())


@router.get("/live-events/{event_id}", response_model=dict)
def live_event(event_id: int, geo: GeoClient = _DEP) -> Any:
    return _reply(geo.live_event(event_id))


@router.get("/commute/{geoid}", response_model=dict)
def commute(
    geoid: str,
    geo: GeoClient = _DEP,
    year: int = 2023,
    limit: int = Query(15, ge=1, le=100),
) -> Any:
    return _reply(geo.commute(geoid, year=year, limit=limit))


@router.get("/correlate", response_model=dict)
def correlate(
    x: str,
    y: str,
    geo: GeoClient = _DEP,
    level: str = "county",
    period: dt.date | None = None,
    x_period: dt.date | None = None,
    y_period: dt.date | None = None,
) -> Any:
    return _reply(
        geo.correlate(
            x, y, level=level, period=period, x_period=x_period, y_period=y_period
        )
    )
