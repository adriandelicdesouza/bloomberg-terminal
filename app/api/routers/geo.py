"""GIS proxy routes (#184, over #110): thin reads of ``packages/geo``.

The GIS service is external. These routes never call it directly: every call
goes through ``platform_geo.GeoClient``. A GIS failure returns HTTP 503 with
``{"status": "unavailable", "reason": ...}`` so the page can show
"GIS unavailable" and substitute nothing. Payloads pass through unchanged.
"""

from __future__ import annotations

import datetime as dt
import re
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


# GIS serves vector tiles at /api/tiles/{level}/{z}/{x}/{y}.pbf. The browser gets them
# through /api/geo/tiles/... (.mvt).
_GIS_TILE = re.compile(r"/api/tiles/([^/]+)/(\{z\}|\d+)/(\{x\}|\d+)/(\{y\}|\d+)\.pbf$")


def _rewrite_style(style: Any) -> Any:
    """Point every tile URL at /api/geo/tiles and refuse any other absolute URL.

    On refusal the route returns 503, so the page never loads GIS URLs
    (sprites, glyphs) directly from the browser.
    """
    bad: list[str] = []

    def walk(node: Any, key: str | None = None) -> Any:
        if isinstance(node, dict):
            return {k: walk(v, k) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v, key) for v in node]
        if isinstance(node, str) and node.startswith(("http://", "https://")):
            m = _GIS_TILE.search(node)
            if key == "tiles" and m:
                g = m.groups()
                return f"/api/geo/tiles/{g[0]}/{g[1]}/{g[2]}/{g[3]}.mvt"
            bad.append(node[:120])
        return node

    rewritten = walk(style)
    if bad:
        return JSONResponse(
            status_code=503,
            content=GeoUnavailableBody(
                reason="GIS unavailable: style references a URL that is not proxied",
                route="style",
                kind="bad_response",
            ).model_dump(),
        )
    return rewritten


def _attributes(payload: Any) -> Any:
    """Shape a feature as {attributes: [{field, value}]}; refuse other payloads.

    GIS /api/feature returns identity fields plus a ``values`` list. Each indicator
    becomes one attribute row, so the page shows what GIS sent.
    """
    if isinstance(payload, dict) and isinstance(payload.get("attributes"), list):
        return payload
    if isinstance(payload, dict) and isinstance(payload.get("properties"), dict):
        props = payload["properties"]
        return {
            "attributes": [
                {"field": str(k), "value": "" if v is None else str(v)}
                for k, v in props.items()
            ]
        }
    if not isinstance(payload, dict) or not isinstance(payload.get("values"), list):
        return JSONResponse(
            status_code=503,
            content=GeoUnavailableBody(
                reason="GIS unavailable: feature payload has no attributes",
                route="feature_attributes",
                kind="bad_response",
            ).model_dump(),
        )

    def text(v: Any) -> str:
        return "" if v is None else str(v)

    rows = [
        {"field": "Name", "value": text(payload.get("name"))},
        {"field": "GEOID", "value": text(payload.get("geoid"))},
        {"field": "Land area (km²)", "value": text(payload.get("landKm2"))},
        {"field": "Water area (km²)", "value": text(payload.get("waterKm2"))},
    ]
    for v in payload["values"]:
        if not isinstance(v, dict):
            continue
        label = text(v.get("label") or v.get("indicator"))
        unit = text(v.get("unit"))
        period = text(v.get("period"))
        value = text(v.get("value"))
        if unit:
            value = f"{value} {unit}"
        if period:
            value = f"{value} ({period})"
        rows.append({"field": label, "value": value})
    return {"attributes": rows}


@router.get("/style", response_model=None)
def style(geo: GeoClient = _DEP) -> Any:
    result = geo.style()
    if isinstance(result, GeoUnavailable):
        return _reply(result)
    return _rewrite_style(result)


@router.get("/features/{layer}/{feature_id}", response_model=dict)
def features(layer: str, feature_id: str, geo: GeoClient = _DEP) -> Any:
    result = geo.feature_attributes(layer, feature_id)
    if isinstance(result, GeoUnavailable):
        return _reply(result)
    return _attributes(result)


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
