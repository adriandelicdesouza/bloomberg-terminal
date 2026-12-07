"""/api/macro response shape (issue #77). Pins the shape the page reads; the data now
comes through the economics facade, so the upstream calls are mocked here."""

import httpx
import pytest
from fastapi.testclient import TestClient
from platform_data.adapters.boc_valet import BocValetProvider
from platform_data.adapters.fred import FredProvider
from platform_data.economics import EconSeries, SeedRegistry
from platform_data.ratelimit import RateLimit, RateLimiter

from backend import main

FRED_CSV = b"observation_date,X\n2026-11-30,1.5\n2026-12-01,.\n2026-12-02,2.5\n"
BOC_JSON = {"observations": [{"d": "2026-12-01", "V39079": {"v": "2.25"}}]}
KEYS = set(main.FRED_SERIES) | set(main.EXTRA_FRED_SERIES) | {"boc_rate"}


def _handler(request: httpx.Request) -> httpx.Response:
    if request.url.host == "fred.stlouisfed.org":
        series = request.url.params["id"]
        return httpx.Response(200, content=FRED_CSV.replace(b"X", series.encode()))
    return httpx.Response(200, json=BOC_JSON)


@pytest.fixture
def client(monkeypatch):
    econ = EconSeries(
        SeedRegistry(),
        {
            "FRED": FredProvider(
                transport=httpx.MockTransport(_handler),
                limiter=RateLimiter(RateLimit(per_second=1000)),
            ),
            "BOC": BocValetProvider(transport=httpx.MockTransport(_handler)),
        },
    )
    main._econ_source.cache_clear()
    monkeypatch.setattr(main, "_econ_source", lambda: econ)
    monkeypatch.setattr(main, "cache_get", lambda *a, **k: None)
    monkeypatch.setattr(main, "cache_set", lambda *a, **k: None)
    return TestClient(main.app)


def test_macro_response_shape_is_pinned(client) -> None:
    body = client.get("/api/macro").json()
    assert set(body) == KEYS
    for key in KEYS - {"boc_rate"}:
        entry = body[key]
        assert set(entry) == {"series", "latest", "error"}
        assert entry["series"] == [
            {"date": "2026-11-30", "value": 1.5},
            {"date": "2026-12-02", "value": 2.5},
        ]
        assert entry["latest"] == {"date": "2026-12-02", "value": 2.5}
        assert entry["error"] is None
    assert body["boc_rate"] == {
        "series": [],
        "latest": {"date": "2026-12-01", "value": 2.25},
    }


def test_failed_series_keeps_empty_shape(monkeypatch, client) -> None:
    def down(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    econ = EconSeries(
        SeedRegistry(),
        {
            "FRED": FredProvider(
                transport=httpx.MockTransport(down),
                limiter=RateLimiter(RateLimit(per_second=1000)),
            ),
            "BOC": BocValetProvider(transport=httpx.MockTransport(down)),
        },
    )
    monkeypatch.setattr(main, "_econ_source", lambda: econ)
    body = client.get("/api/macro").json()
    assert set(body) == KEYS
    assert body["fed_rate"] == {"series": [], "latest": None, "error": "unavailable"}
    assert body["boc_rate"] == {"series": [], "latest": {}}
