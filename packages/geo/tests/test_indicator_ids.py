"""Indicator ids: /api/layers uses ind- ids, other routes take bare ids."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from platform_geo import GeoClient, GeoSettings
from platform_geo.client import bare_indicator_id

BASE = "http://gis.test"
RECORDINGS = json.loads(
    (Path(__file__).parent / "fixtures" / "recorded_responses.json").read_text(
        encoding="utf-8"
    )
)


def test_bare_indicator_id_strips_only_the_layer_prefix() -> None:
    assert bare_indicator_id("ind-median_hh_income") == "median_hh_income"
    assert bare_indicator_id("median_hh_income") == "median_hh_income"
    assert bare_indicator_id("ind-") == ""
    assert bare_indicator_id("indicator_x") == "indicator_x"


@pytest.mark.parametrize(
    ("call", "expected_path"),
    [
        (
            lambda c: c.breaks("county", "ind-median_hh_income"),
            "/api/breaks/county/median_hh_income",
        ),
        (
            lambda c: c.periods("county", "ind-fred_pcpi"),
            "/api/periods/county/fred_pcpi",
        ),
        (
            lambda c: c.series("county", "06037", "ind-median_hh_income"),
            "/api/series/county/06037/median_hh_income",
        ),
    ],
)
def test_client_sends_bare_id_on_path(call, expected_path: str) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={})

    with GeoClient(
        GeoSettings(base_url=BASE), transport=httpx.MockTransport(handler)
    ) as c:
        call(c)
    assert [r.url.path for r in seen] == [expected_path]


def test_client_sends_bare_ids_in_correlate_query() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={})

    with GeoClient(
        GeoSettings(base_url=BASE), transport=httpx.MockTransport(handler)
    ) as c:
        c.correlate("ind-fred_unemployment", "fred_pcpi")
    params = dict(seen[0].url.params)
    assert params["x"] == "fred_unemployment"
    assert params["y"] == "fred_pcpi"


def test_layers_recording_uses_levels_and_layers_shape() -> None:
    body = RECORDINGS["layers"]["body"]
    assert set(body) == {"levels", "layers"}
    assert "categories" not in body
    assert all(level["id"] for level in body["levels"])
    for layer in body["layers"]:
        assert {"id", "label", "category"} <= set(layer)


def test_indicator_layers_resolve_to_their_bare_indicator() -> None:
    # Basemaps, satellite and live feeds have no `indicator` field and are skipped.
    layers = RECORDINGS["layers"]["body"]["layers"]
    indicators = [layer for layer in layers if "indicator" in layer]
    assert indicators
    for layer in indicators:
        assert layer["id"].startswith("ind-")
        assert bare_indicator_id(layer["id"]) == layer["indicator"]
