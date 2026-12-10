"""GET /api/news (#151): unavailable until something is stored, then attributed items.

Needs PF_TEST_DATABASE_URL. The module fixture resets the schema.
"""

from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import text

from app.api.db.models_source import NewsHeadline
from tests.api.conftest import DB_URL

pytestmark = pytest.mark.skipif(not DB_URL, reason="needs PF_TEST_DATABASE_URL")
NOW = dt.datetime(2026, 12, 10, 12, 0, tzinfo=dt.UTC)


def _clear(session_factory) -> None:
    with session_factory() as s:
        s.execute(text("DELETE FROM source.news_headlines"))
        s.commit()


def _add(session_factory, title: str, query: str, source: str, link: str) -> None:
    with session_factory() as s:
        s.add(
            NewsHeadline(
                provider="gdelt",
                source=source,
                query=query,
                title=title,
                link=link,
                published=NOW,
                retrieved_at=NOW,
            )
        )
        s.commit()


def test_unavailable_with_reason_when_nothing_is_stored(
    client, session_factory
) -> None:
    _clear(session_factory)
    body = client.get("/api/news").json()
    assert body["status"] == "unavailable"
    assert "news_refresh" in body["reason"]
    assert body["items"] == []


def test_items_carry_provider_source_link_and_retrieval_time(
    client, session_factory
) -> None:
    _clear(session_factory)
    _add(
        session_factory,
        "Rates rise",
        "federal reserve",
        "Example Wire",
        "https://x.test/1",
    )
    body = client.get("/api/news").json()
    assert body["status"] == "ok"
    item = body["items"][0]
    assert item["title"] == "Rates rise"
    assert item["provider"] == "gdelt" and item["source"] == "Example Wire"
    assert item["link"] == "https://x.test/1"
    assert item["retrieved_at"] is not None


def test_query_and_source_filters_and_empty_match(client, session_factory) -> None:
    _clear(session_factory)
    _add(session_factory, "A", "federal reserve", "Wire One", "https://x.test/a")
    _add(session_factory, "B", "stock market", "Wire Two", "https://x.test/b")
    by_query = client.get("/api/news", params={"query": "stock market"}).json()
    assert [i["title"] for i in by_query["items"]] == ["B"]
    by_source = client.get("/api/news", params={"source": "Wire One"}).json()
    assert [i["title"] for i in by_source["items"]] == ["A"]
    none = client.get("/api/news", params={"source": "Nobody"}).json()
    assert none["status"] == "ok" and none["items"] == []
