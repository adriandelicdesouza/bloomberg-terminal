"""GEO style and feature paths (#133), checked against the GIS service routes.

GIS has no /api/style and no /api/features route. The client builds the style from
/api/layers levels and reads features from /api/feature/{level}/{geoid}.
No network: httpx.MockTransport answers each path.
"""

from __future__ import annotations

import httpx
from platform_geo import GeoClient, GeoSettings, GeoUnavailable

LAYERS = {
    "levels": [
        {"id": "state", "label": "State", "minzoom": 0, "maxzoom": 4},
        {"id": "county", "label": "County", "minzoom": 4, "maxzoom": 8},
    ],
    "layers": [],
}


def _client(seen: list[str], layers_status: int = 200) -> GeoClient:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        if request.url.path == "/api/layers":
            return httpx.Response(layers_status, json=LAYERS)
        if request.url.path == "/api/feature/county/06037":
            return httpx.Response(200, json={"name": "Los Angeles", "values": []})
        return httpx.Response(404, json={"detail": "not found"})

    return GeoClient(
        GeoSettings(base_url="http://gis.test", timeout_s=5),
        transport=httpx.MockTransport(handler),
    )


def test_style_is_built_from_gis_levels_and_points_tiles_at_the_proxy():
    seen: list[str] = []
    style = _client(seen).style()
    assert seen == ["/api/layers"]  # GIS has no /api/style
    assert style["version"] == 8
    assert style["sources"]["units-county"]["tiles"] == [
        "/api/geo/tiles/county/{z}/{x}/{y}.mvt"
    ]
    assert style["sources"]["units-county"]["minzoom"] == 4
    fill = next(x for x in style["layers"] if x["id"] == "units-fill-state")
    assert fill["source-layer"] == "units" and fill["maxzoom"] == 4


def test_style_with_no_levels_is_unavailable_not_invented():
    bad = GeoClient(
        GeoSettings(base_url="http://gis.test", timeout_s=5),
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, json={"levels": []})
        ),
    ).style()
    assert isinstance(bad, GeoUnavailable) and bad.kind == "bad_response"


def test_style_when_gis_is_down_is_unavailable():
    down = _client([], layers_status=500).style()
    assert isinstance(down, GeoUnavailable)


def test_feature_uses_gis_feature_path_with_level_from_the_map_source():
    seen: list[str] = []
    client = _client(seen)
    assert client.feature_attributes("units-county", "06037") == {
        "name": "Los Angeles",
        "values": [],
    }
    assert client.feature_attributes("county", "06037")["name"] == "Los Angeles"
    # The second call is served from the TTL cache, so GIS is asked once.
    assert seen == ["/api/feature/county/06037"]
