"""Contract tests: each GIS route is called with the recorded path and query.

The response must equal the recorded body. No network is used; httpx.MockTransport
replays fixtures/recorded_responses.json.
"""

from __future__ import annotations

import base64
import json
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest
from platform_geo import GeoClient, GeoSettings
from platform_geo.client import TTL_S

BASE = "http://gis.test"
RECORDINGS = json.loads(
    (Path(__file__).parent / "fixtures" / "recorded_responses.json").read_text(
        encoding="utf-8"
    )
)


def _client(transport: httpx.MockTransport) -> GeoClient:
    return GeoClient(GeoSettings(base_url=BASE, timeout_s=5), transport=transport)


def _replay(
    recording: dict[str, Any],
) -> tuple[httpx.MockTransport, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        assert request.url.path == recording["path"]
        assert dict(request.url.params) == recording["query"]
        if "body_base64" in recording:
            return httpx.Response(
                recording["status"],
                content=base64.b64decode(recording["body_base64"]),
                headers={"content-type": "application/vnd.mapbox-vector-tile"},
            )
        return httpx.Response(recording["status"], json=recording["body"])

    return httpx.MockTransport(handler), seen


CALLS: dict[str, Any] = {
    "health": lambda c: c.health(),
    "layers": lambda c: c.layers(),
    "tile": lambda c: c.tile(
        "county", 5, 8, 12, indicator="median_hh_income", period=date(2023, 12, 31)
    ),
    # Layer ids from /api/layers carry the `ind-` prefix; the client must send bare ids.
    "breaks": lambda c: c.breaks("county", "ind-median_hh_income"),
    "periods": lambda c: c.periods("county", "ind-median_hh_income"),
    "feature": lambda c: c.feature("county", "06037"),
    "series": lambda c: c.series("county", "06037", "ind-median_hh_income"),
    "news": lambda c: c.news("county", "06037"),
    "live_events": lambda c: c.live_events(
        bbox=(-118.7, 33.7, -117.6, 34.4), types=["fire", "quake"]
    ),
    "live_events_status": lambda c: c.live_events_status(),
    "live_event": lambda c: c.live_event(47741),
    "search": lambda c: c.search("Los"),
    "interstates": lambda c: c.interstates((-118.7, 33.7, -117.6, 34.4)),
    "interstate_tile": lambda c: c.interstate_tile(6, 10, 24),
    "interstate_breaks": lambda c: c.interstate_breaks(),
    "commute": lambda c: c.commute("06037"),
    "correlate": lambda c: c.correlate("ind-fred_unemployment", "ind-fred_pcpi"),
}


def test_recordings_cover_all_seventeen_routes() -> None:
    # 17 GIS routes (health counted once), each with a typed client method.
    assert set(CALLS) == set(RECORDINGS) - {"_provenance"}
    assert len(CALLS) == 17


@pytest.mark.parametrize("name", sorted(CALLS))
def test_recorded_response_round_trips(name: str) -> None:
    recording = RECORDINGS[name]
    transport, seen = _replay(recording)
    with _client(transport) as client:
        result = CALLS[name](client)
    assert len(seen) == 1
    if "body_base64" in recording:
        assert result == base64.b64decode(recording["body_base64"])
    else:
        assert result == recording["body"]


def test_tile_204_is_empty_not_unavailable() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(204))
    with _client(transport) as client:
        assert client.tile("county", 8, 12, 5) == b""


def test_every_route_has_a_cache_ttl() -> None:
    assert set(TTL_S) == set(CALLS)
    assert TTL_S["health"] == 0
    assert TTL_S["live_events"] < TTL_S["breaks"]
