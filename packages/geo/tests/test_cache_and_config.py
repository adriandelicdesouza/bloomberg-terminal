"""Per-route TTL cache and environment configuration."""

from __future__ import annotations

from datetime import date

import httpx
import pytest
from platform_geo import GeoClient, GeoConfigError, GeoSettings, TTLCache

BASE = "http://gis.test"


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _counting(
    body: object = {"ok": True},
) -> tuple[httpx.MockTransport, dict[str, int]]:
    counter = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        counter["n"] += 1
        return httpx.Response(200, json=body)

    return httpx.MockTransport(handler), counter


def test_cached_route_hits_transport_once_within_ttl() -> None:
    clock = FakeClock()
    transport, counter = _counting()
    client = GeoClient(
        GeoSettings(base_url=BASE),
        transport=transport,
        cache=TTLCache(clock=clock),
    )
    client.breaks("county", "median_income", period=date(2023, 1, 1))
    client.breaks("county", "median_income", period=date(2023, 1, 1))
    assert counter["n"] == 1

    clock.now += 3601  # breaks TTL is one hour
    client.breaks("county", "median_income", period=date(2023, 1, 1))
    assert counter["n"] == 2


def test_different_params_are_different_cache_keys() -> None:
    transport, counter = _counting()
    client = GeoClient(
        GeoSettings(base_url=BASE), transport=transport, cache=TTLCache()
    )
    client.breaks("county", "median_income")
    client.breaks("county", "median_income", period=date(2023, 1, 1))
    assert counter["n"] == 2


def test_health_is_never_cached() -> None:
    transport, counter = _counting({"status": "ok"})
    client = GeoClient(
        GeoSettings(base_url=BASE), transport=transport, cache=TTLCache()
    )
    client.health()
    client.health()
    assert counter["n"] == 2


def test_cache_evicts_soonest_expiring_entry_when_full() -> None:
    clock = FakeClock()
    cache = TTLCache(max_entries=2, clock=clock)
    cache.set("a", 1, 10)
    clock.now += 1
    cache.set("b", 2, 100)
    cache.set("c", 3, 100)
    assert cache.get("a") is None
    assert cache.get("b") == 2
    assert cache.get("c") == 3


def test_live_events_param_encoding() -> None:
    seen: list[httpx.URL] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url)
        return httpx.Response(200, json={"type": "FeatureCollection"})

    client = GeoClient(
        GeoSettings(base_url=BASE), transport=httpx.MockTransport(handler)
    )
    client.live_events(types=["fire"], active=False, limit=10)
    query = dict(seen[-1].params)
    assert query == {"types": "fire", "active": "false", "limit": "10"}


def test_bbox_must_have_four_values() -> None:
    client = GeoClient(
        GeoSettings(base_url=BASE), transport=httpx.MockTransport(lambda r: None)
    )
    with pytest.raises(ValueError):
        client.interstates((1.0, 2.0, 3.0))


def test_settings_from_env_defaults() -> None:
    settings = GeoSettings.from_env({})
    assert settings == GeoSettings(base_url=None, auth_mode="none", timeout_s=10.0)


def test_settings_from_env_reads_values_and_strips_trailing_slash() -> None:
    settings = GeoSettings.from_env(
        {
            "GEO_BASE_URL": "http://geo.internal:8000/",
            "GEO_AUTH_MODE": "none",
            "GEO_TIMEOUT_S": "2.5",
        }
    )
    assert settings.base_url == "http://geo.internal:8000"
    assert settings.timeout_s == 2.5


@pytest.mark.parametrize(
    "env",
    [
        {"GEO_BASE_URL": "ftp://geo"},
        {"GEO_BASE_URL": "not a url"},
        {"GEO_AUTH_MODE": "bearer"},
        {"GEO_TIMEOUT_S": "soon"},
        {"GEO_TIMEOUT_S": "0"},
    ],
)
def test_invalid_env_is_rejected(env: dict[str, str]) -> None:
    with pytest.raises(GeoConfigError):
        GeoSettings.from_env(env)
