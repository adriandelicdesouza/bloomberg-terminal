"""Typed client for the external GIS service (geospatial-intelligence, D7b).

Every public method returns its payload on success, or GeoUnavailable on failure.
Nothing here raises for a GIS outage, so callers cannot render stale or fake data.
Payloads are returned as the JSON the GIS service produces; they are not reshaped.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime
from typing import Any

import httpx

from .cache import TTLCache
from .config import GeoSettings
from .errors import GeoUnavailable, UnavailableKind

JSON = Any  # the GIS JSON payload, returned unchanged

# Per-route cache lifetimes (seconds). Tiles and breaks change slowly; live events fast.
# health is never cached. Failures are never cached.
TTL_S: dict[str, float] = {
    "health": 0,
    "layers": 3600,
    "tile": 3600,
    "breaks": 3600,
    "periods": 3600,
    "feature": 600,
    "series": 3600,
    "news": 300,
    "live_events": 30,
    "live_events_status": 30,
    "live_event": 30,
    "search": 300,
    "interstates": 3600,
    "interstate_tile": 3600,
    "interstate_breaks": 3600,
    "commute": 3600,
    "correlate": 3600,
}
# Routes added for the GEO page (#133). Kept out of TTL_S until their recordings are
# captured (test_contract.py pins TTL_S to the 17 recorded routes).
EXTRA_TTL_S: dict[str, float] = {"style": 3600, "feature_attributes": 600}

_STATUS_KIND: dict[int, UnavailableKind] = {
    404: "not_found",
    400: "rejected",
    422: "rejected",
}


def _param(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, datetime | date):
        return value.isoformat()
    return str(value)


def _clean(params: Mapping[str, Any]) -> dict[str, str]:
    return {k: _param(v) for k, v in params.items() if v is not None}


_LAYER_ID_PREFIX = "ind-"


def bare_indicator_id(indicator: str) -> str:
    """Return the bare indicator id. /api/layers lists ids as `ind-<id>`, but
    breaks, periods, series and correlate accept only the bare id (prefixed ids 404)."""
    return indicator.removeprefix(_LAYER_ID_PREFIX)


def _bbox(bbox: Sequence[float]) -> str:
    if len(bbox) != 4:
        raise ValueError("bbox needs four values: minLon, minLat, maxLon, maxLat")
    return ",".join(repr(float(v)) for v in bbox)


class GeoClient:
    def __init__(
        self,
        settings: GeoSettings,
        *,
        transport: httpx.BaseTransport | None = None,
        cache: TTLCache | None = None,
    ) -> None:
        self._cache = cache if cache is not None else TTLCache()
        self._http: httpx.Client | None = None
        if settings.base_url is not None:
            self._http = httpx.Client(
                base_url=settings.base_url,
                timeout=settings.timeout_s,
                transport=transport,
                headers={
                    "Accept": "application/json, application/vnd.mapbox-vector-tile"
                },
            )

    def close(self) -> None:
        if self._http is not None:
            self._http.close()

    def __enter__(self) -> GeoClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # --- transport ---

    def _fetch(
        self,
        route: str,
        path: str,
        params: Mapping[str, Any] | None,
        parse: Callable[[httpx.Response], Any],
    ) -> Any | GeoUnavailable:
        if self._http is None:
            return GeoUnavailable(
                route, "not_configured", detail="GEO_BASE_URL is not set"
            )
        query = _clean(params or {})
        key = (route, path, tuple(sorted(query.items())))
        ttl = TTL_S.get(route, EXTRA_TTL_S.get(route, 0))
        if ttl:
            hit = self._cache.get(key)
            if hit is not None:
                return hit
        try:
            response = self._http.get(path, params=query)
        except httpx.TimeoutException as exc:
            return GeoUnavailable(route, "timeout", detail=str(exc)[:200])
        except httpx.HTTPError as exc:  # connect, read, protocol and proxy errors
            return GeoUnavailable(route, "unreachable", detail=str(exc)[:200])

        if response.status_code >= 400:
            kind = _STATUS_KIND.get(response.status_code)
            if kind is None:
                kind = "server_error" if response.status_code >= 500 else "http_error"
            return GeoUnavailable(route, kind, status=response.status_code)

        try:
            value = parse(response)
        except ValueError:
            return GeoUnavailable(route, "bad_response", status=response.status_code)
        if ttl:
            self._cache.set(key, value, ttl)
        return value

    def _json(
        self, route: str, path: str, params: Mapping[str, Any] | None = None
    ) -> JSON | GeoUnavailable:
        def parse(response: httpx.Response) -> Any:
            return response.json()  # raises ValueError on a non-JSON body

        return self._fetch(route, path, params, parse)

    def _tile(
        self, route: str, path: str, params: Mapping[str, Any] | None = None
    ) -> bytes | GeoUnavailable:
        def parse(response: httpx.Response) -> bytes:
            if response.status_code == 204:  # no features in this tile
                return b""
            if not response.content:
                raise ValueError("empty tile body")
            return response.content

        return self._fetch(route, path, params, parse)

    # --- service routes (17) ---

    def health(self) -> JSON | GeoUnavailable:
        return self._json("health", "/api/health")

    def layers(self) -> JSON | GeoUnavailable:
        return self._json("layers", "/api/layers")

    def tile(
        self,
        level: str,
        z: int,
        x: int,
        y: int,
        *,
        indicator: str | None = None,
        period: date | None = None,
    ) -> bytes | GeoUnavailable:
        """Census unit vector tile (MVT). Empty bytes mean the tile has no features."""
        return self._tile(
            "tile",
            f"/api/tiles/{level}/{z}/{x}/{y}.pbf",
            {"indicator": indicator, "period": period},
        )

    def breaks(
        self, level: str, indicator: str, *, period: date | None = None
    ) -> JSON | GeoUnavailable:
        return self._json(
            "breaks",
            f"/api/breaks/{level}/{bare_indicator_id(indicator)}",
            {"period": period},
        )

    def periods(self, level: str, indicator: str) -> JSON | GeoUnavailable:
        """Available periods for an indicator, as ISO date strings."""
        return self._json(
            "periods", f"/api/periods/{level}/{bare_indicator_id(indicator)}"
        )

    def feature(
        self, level: str, geoid: str, *, period: date | None = None
    ) -> JSON | GeoUnavailable:
        return self._json(
            "feature", f"/api/feature/{level}/{geoid}", {"period": period}
        )

    def series(self, level: str, geoid: str, indicator: str) -> JSON | GeoUnavailable:
        return self._json(
            "series",
            f"/api/series/{level}/{geoid}/{bare_indicator_id(indicator)}",
        )

    def news(
        self,
        level: str,
        geoid: str,
        *,
        topic: str | None = None,
        limit: int = 25,
    ) -> JSON | GeoUnavailable:
        return self._json(
            "news", f"/api/news/{level}/{geoid}", {"topic": topic, "limit": limit}
        )

    def live_events(
        self,
        *,
        bbox: Sequence[float] | None = None,
        types: Sequence[str] | None = None,
        active: bool = True,
        since: datetime | None = None,
        limit: int = 5000,
    ) -> JSON | GeoUnavailable:
        """Live events as GeoJSON. bbox is (minLon, minLat, maxLon, maxLat)."""
        return self._json(
            "live_events",
            "/api/live-events",
            {
                "bbox": _bbox(bbox) if bbox is not None else None,
                "types": ",".join(types) if types else None,
                "active": active,
                "since": since,
                "limit": limit,
            },
        )

    def live_events_status(self) -> JSON | GeoUnavailable:
        return self._json("live_events_status", "/api/live-events/status")

    def live_event(self, event_id: int) -> JSON | GeoUnavailable:
        return self._json("live_event", f"/api/live-events/{event_id}")

    def search(self, text: str) -> JSON | GeoUnavailable:
        return self._json("search", "/api/search", {"text": text})

    def interstates(
        self, bbox: Sequence[float], *, year: int = 2024
    ) -> JSON | GeoUnavailable:
        return self._json(
            "interstates", "/api/interstates", {"bbox": _bbox(bbox), "year": year}
        )

    def interstate_tile(
        self, z: int, x: int, y: int, *, year: int = 2024
    ) -> bytes | GeoUnavailable:
        return self._tile(
            "interstate_tile", f"/api/interstate-tiles/{z}/{x}/{y}.pbf", {"year": year}
        )

    def interstate_breaks(self, *, year: int = 2024) -> JSON | GeoUnavailable:
        return self._json(
            "interstate_breaks", "/api/interstates/breaks", {"year": year}
        )

    def commute(
        self, geoid: str, *, year: int = 2023, limit: int = 15
    ) -> JSON | GeoUnavailable:
        return self._json(
            "commute", f"/api/commute/{geoid}", {"year": year, "limit": limit}
        )

    def correlate(
        self,
        x: str,
        y: str,
        *,
        level: str = "county",
        period: date | None = None,
        x_period: date | None = None,
        y_period: date | None = None,
    ) -> JSON | GeoUnavailable:
        return self._json(
            "correlate",
            "/api/correlate",
            {
                "level": level,
                "x": bare_indicator_id(x),
                "y": bare_indicator_id(y),
                "period": period,
                "x_period": x_period,
                "y_period": y_period,
            },
        )

    # --- map style and feature attributes (GEO page, #133) ---
    # Checked against geospatial-intelligence app.py (2026-12-07).
    # GIS has no /api/style and no /api/features route. The style is composed here from
    # GIS's /api/layers levels. Attributes come from GIS's /api/feature/{level}/{geoid}.

    def style(self) -> JSON | GeoUnavailable:
        """MapLibre style from the GIS level list; tiles point at the proxy."""
        layers = self.layers()
        if isinstance(layers, GeoUnavailable):
            return GeoUnavailable(
                "style", layers.kind, status=layers.status, detail=layers.detail
            )
        levels = layers.get("levels") if isinstance(layers, dict) else None
        if not isinstance(levels, list) or not levels:
            return GeoUnavailable(
                "style", "bad_response", detail="layers has no levels"
            )
        sources: dict[str, Any] = {}
        map_layers: list[dict[str, Any]] = [
            {"id": "bg", "type": "background", "paint": {"background-color": "#e9ecef"}}
        ]
        for lv in levels:
            if not isinstance(lv, dict) or not isinstance(lv.get("id"), str):
                return GeoUnavailable(
                    "style", "bad_response", detail="level without id"
                )
            lid = lv["id"]
            zoom = {"minzoom": lv.get("minzoom", 0), "maxzoom": lv.get("maxzoom", 23)}
            sources[f"units-{lid}"] = {
                "type": "vector",
                "tiles": [f"/api/geo/tiles/{lid}/{{z}}/{{x}}/{{y}}.mvt"],
                "minzoom": zoom["minzoom"],
                "maxzoom": zoom["maxzoom"],
            }
            map_layers.append(
                {
                    "id": f"units-fill-{lid}",
                    "type": "fill",
                    "source": f"units-{lid}",
                    "source-layer": "units",
                    **zoom,
                    "paint": {"fill-color": "#c9d3dd", "fill-opacity": 0.6},
                }
            )
            map_layers.append(
                {
                    "id": f"units-line-{lid}",
                    "type": "line",
                    "source": f"units-{lid}",
                    "source-layer": "units",
                    **zoom,
                    "paint": {"line-color": "#6c7a89", "line-width": 0.5},
                }
            )
        return {"version": 8, "sources": sources, "layers": map_layers}

    def feature_attributes(self, layer: str, feature_id: str) -> JSON | GeoUnavailable:
        """One GIS feature. ``layer`` is a level id or ``units-<level>``."""
        level = layer.removeprefix("units-")
        return self._json("feature_attributes", f"/api/feature/{level}/{feature_id}")

    @property
    def base_url(self) -> str | None:
        return str(self._http.base_url).rstrip("/") if self._http is not None else None
