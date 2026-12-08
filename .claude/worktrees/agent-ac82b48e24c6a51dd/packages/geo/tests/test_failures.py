"""A down or misbehaving GIS yields GeoUnavailable: never data, never an exception."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
import pytest
from platform_geo import GeoClient, GeoSettings, GeoUnavailable
from platform_geo.client import TTL_S

from .test_contract import CALLS

BASE = "http://gis.test"


def _client(handler: Callable[[httpx.Request], httpx.Response]) -> GeoClient:
    return GeoClient(GeoSettings(base_url=BASE), transport=httpx.MockTransport(handler))


def _raise(exc: Exception) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        raise exc

    return handler


def _status(code: int, body: Any = None) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        return (
            httpx.Response(code, json=body)
            if body is not None
            else httpx.Response(code)
        )

    return handler


@pytest.mark.parametrize("name", sorted(CALLS))
def test_connection_refused_is_unavailable_on_every_route(name: str) -> None:
    with _client(_raise(httpx.ConnectError("connection refused"))) as client:
        result = CALLS[name](client)
    assert isinstance(result, GeoUnavailable)
    assert result.kind == "unreachable"
    assert result.route in TTL_S
    assert not result  # a failure is falsy


@pytest.mark.parametrize("name", sorted(CALLS))
def test_timeout_is_unavailable_on_every_route(name: str) -> None:
    with _client(_raise(httpx.ReadTimeout("slow"))) as client:
        result = CALLS[name](client)
    assert isinstance(result, GeoUnavailable)
    assert result.kind == "timeout"


@pytest.mark.parametrize(
    ("status", "kind"),
    [
        (500, "server_error"),
        (503, "server_error"),
        (404, "not_found"),
        (400, "rejected"),
        (422, "rejected"),
        (418, "http_error"),
    ],
)
def test_http_status_maps_to_kind(status: int, kind: str) -> None:
    with _client(_status(status)) as client:
        result = client.health()
    assert result == GeoUnavailable("health", kind, status=status, detail="")


def test_non_json_body_is_bad_response_not_data() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>proxy error</html>")

    with _client(handler) as client:
        result = client.layers()
    assert isinstance(result, GeoUnavailable)
    assert result.kind == "bad_response"


def test_empty_tile_body_on_200_is_bad_response() -> None:
    with _client(_status(200)) as client:
        result = client.tile("county", 8, 12, 5)
    assert isinstance(result, GeoUnavailable)
    assert result.kind == "bad_response"


def test_unset_base_url_is_not_configured_and_makes_no_request() -> None:
    def handler(
        request: httpx.Request,
    ) -> httpx.Response:  # pragma: no cover - must not run
        raise AssertionError("no request expected without GEO_BASE_URL")

    client = GeoClient(
        GeoSettings(base_url=None), transport=httpx.MockTransport(handler)
    )
    result = client.health()
    assert result == GeoUnavailable(
        "health", "not_configured", detail="GEO_BASE_URL is not set"
    )


def test_failures_are_not_cached() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(503)
        return httpx.Response(200, json={"status": "ok"})

    with _client(handler) as client:
        first = client.feature("county", "06037")
        second = client.feature("county", "06037")
    assert isinstance(first, GeoUnavailable)
    assert second == {"status": "ok"}
    assert calls["n"] == 2
