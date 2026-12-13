"""GET /api/news (#151): live headlines from the adapters, cached, nothing stored.

The news sources are fakes, so no request is made. No database is needed.
"""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

import pytest
from platform_data.provider import ErrorKind, ProviderError
from platform_data.result import Err, Ok

from app.api.routers import news

NOW = dt.datetime.now(dt.UTC).replace(microsecond=0)


class FakeSource:
    def __init__(self, id_: str, items=None, error: str | None = None):
        self.id = id_
        self.items = items or {}
        self.error = error

    def headlines(self, query, since):
        if self.error:
            return Err(ProviderError(self.id, ErrorKind.UNAVAILABLE, self.error))
        return Ok(self.items.get(query, []))


def _h(title, link, source="Wire", when=NOW):
    return SimpleNamespace(
        provider="x",
        source=source,
        title=title,
        link=link,
        published=when,
        retrieved_at=NOW,
    )


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.api.main import create_app

    return TestClient(create_app(session_factory=None), client=("192.168.2.40", 50000))


@pytest.fixture(autouse=True)
def _fresh_cache(monkeypatch):
    news._cache.clear()
    yield
    news._cache.clear()


def _use(monkeypatch, sources):
    monkeypatch.setattr(news, "_sources", lambda: sources)


def test_live_rows_carry_feed_source_and_link(client, monkeypatch) -> None:
    _use(
        monkeypatch,
        [FakeSource("gdelt", {"ACME": [_h("Acme beats", "https://x.test/a")]})],
    )
    body = client.get("/api/news", params={"instrument": "acme"}).json()
    assert body["status"] == "ok"
    row = body["rows"][0]
    assert row["title"] == "Acme beats" and row["feed"] == "GDELT"
    assert row["source_name"] == "Wire" and row["link"] == "https://x.test/a"
    assert row["tickers"] == []


def test_rss_is_filtered_by_a_typed_query(client, monkeypatch) -> None:
    rss = FakeSource(
        "rss",
        {
            "fed": [
                _h("Fed holds rates", "https://x.test/1"),
                _h("Oil up", "https://x.test/2"),
            ]
        },
    )
    _use(monkeypatch, [rss])
    rows = client.get("/api/news", params={"q": "fed"}).json()["rows"]
    assert [r["title"] for r in rows] == ["Fed holds rates"]


def test_rss_without_a_query_keeps_all_general_headlines(client, monkeypatch) -> None:
    rss = FakeSource(
        "rss",
        {
            "stock market": [
                _h("Stock market up", "https://x.test/1"),
                _h("Oil up", "https://x.test/2"),
            ]
        },
    )
    _use(monkeypatch, [rss])
    rows = client.get("/api/news").json()["rows"]
    assert sorted(r["title"] for r in rows) == ["Oil up", "Stock market up"]


def test_a_rate_limit_does_not_block_the_next_request(client, monkeypatch) -> None:
    calls = []

    class Limited(FakeSource):
        def headlines(self, query, since):
            calls.append(query)
            return super().headlines(query, since)

    _use(monkeypatch, [Limited("gdelt", error="HTTP 429")])
    first = client.get("/api/news", params={"q": "tesla"}).json()
    second = client.get("/api/news", params={"q": "apple"}).json()
    assert "rate limited" in first["sources_status"]["GDELT"]["reason"]
    assert "rate limited" in second["sources_status"]["GDELT"]["reason"]
    assert calls == ["tesla", "apple"]  # the provider was called again, no cooldown


def test_a_failing_source_is_reported_with_its_reason(client, monkeypatch) -> None:
    _use(
        monkeypatch,
        [
            FakeSource("gdelt", error="HTTP 429"),
            FakeSource(
                "rss", {"stock market": [_h("Stock market up", "https://x.test/u")]}
            ),
        ],
    )
    body = client.get("/api/news").json()
    assert body["status"] == "ok"
    assert body["sources_status"]["GDELT"]["ok"] is False
    assert "rate limited" in body["sources_status"]["GDELT"]["reason"]
    assert body["sources_status"]["RSS"]["ok"] is True


def test_every_source_failing_is_unavailable(client, monkeypatch) -> None:
    _use(
        monkeypatch,
        [FakeSource("gdelt", error="HTTP 503"), FakeSource("rss", error="timeout")],
    )
    body = client.get("/api/news").json()
    assert body["status"] == "unavailable" and "503" in body["reason"]
    assert body["rows"] == []


def test_answers_are_cached_for_five_minutes(client, monkeypatch) -> None:
    calls = []

    class Counting(FakeSource):
        def headlines(self, query, since):
            calls.append(query)
            return Ok([])

    _use(monkeypatch, [Counting("gdelt")])
    client.get("/api/news", params={"q": "oil"})
    client.get("/api/news", params={"q": "oil"})
    assert calls == ["oil"]


def test_nothing_is_written_to_the_database(client, monkeypatch) -> None:
    _use(
        monkeypatch,
        [
            FakeSource(
                "rss", {"stock market": [_h("Stock market up", "https://x.test/u")]}
            )
        ],
    )
    assert client.get("/api/news").json()["rows"]
    assert not hasattr(news, "NewsHeadline")


def test_headlines_are_tagged_with_the_symbols_they_name(client, monkeypatch) -> None:
    _use(
        monkeypatch,
        [
            FakeSource(
                "rss",
                {
                    "stock market": [
                        _h("Stock market: ACME beats; NVDA slips", "https://x.test/t"),
                        _h("Stock market: ACMEX fund", "https://x.test/u"),
                    ]
                },
            )
        ],
    )
    monkeypatch.setattr(news, "_known_symbols", lambda request: {"ACME", "NVDA"})
    rows = client.get("/api/news", params={"q": "stock market"}).json()["rows"]
    tags = {r["title"]: r["tickers"] for r in rows}
    assert tags["Stock market: ACME beats; NVDA slips"] == ["ACME", "NVDA"]
    assert tags["Stock market: ACMEX fund"] == []
