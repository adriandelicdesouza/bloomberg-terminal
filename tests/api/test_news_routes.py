"""GET /api/news (#151): unavailable until something is stored, then spec-shaped rows.

Needs PF_TEST_DATABASE_URL. The module fixture resets the schema.
"""

from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import text

from app.api.db.models_source import NewsHeadline
from tests.api.conftest import DB_URL

pytestmark = pytest.mark.skipif(not DB_URL, reason="needs PF_TEST_DATABASE_URL")
NOW = dt.datetime.now(dt.UTC).replace(microsecond=0)


def _clear(session_factory) -> None:
    with session_factory() as s:
        s.execute(text("DELETE FROM source.news_headlines"))
        s.commit()


def _add(session_factory, title, query, provider, source, link, published=NOW) -> None:
    with session_factory() as s:
        s.add(
            NewsHeadline(
                provider=provider,
                source=source,
                query=query,
                title=title,
                link=link,
                published=published,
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
    assert body["rows"] == []


def test_rows_carry_spec_fields_and_feed_label(client, session_factory) -> None:
    _clear(session_factory)
    _add(
        session_factory,
        "Rates rise",
        "federal reserve",
        "gdelt",
        "Example Wire",
        "https://x.test/1",
    )
    body = client.get("/api/news").json()
    assert body["status"] == "ok"
    row = body["rows"][0]
    assert row["title"] == "Rates rise"
    assert row["source_name"] == "Example Wire" and row["feed"] == "GDELT"
    assert row["link"] == "https://x.test/1" and row["published_at"] is not None
    assert row["tickers"] == []
    assert "GDELT" in body["sources_status"] and body["as_of"] is not None


def test_text_instrument_and_feed_filters(client, session_factory) -> None:
    _clear(session_factory)
    _add(session_factory, "Acme beats", "ACME", "gdelt", "Wire One", "https://x.test/a")
    _add(
        session_factory,
        "Markets calm",
        "stock market",
        "rss",
        "Wire Two",
        "https://x.test/b",
    )
    by_q = client.get("/api/news", params={"q": "markets"}).json()
    assert [r["title"] for r in by_q["rows"]] == ["Markets calm"]
    by_ticker = client.get("/api/news", params={"instrument": "acme"}).json()
    assert [r["title"] for r in by_ticker["rows"]] == ["Acme beats"]
    by_feed = client.get("/api/news", params={"source": "rss"}).json()
    assert [r["feed"] for r in by_feed["rows"]] == ["RSS"]


def test_since_drops_older_rows_and_no_match_is_empty(client, session_factory) -> None:
    _clear(session_factory)
    old = NOW - dt.timedelta(days=10)
    _add(
        session_factory,
        "Old",
        "stock market",
        "rss",
        "Wire",
        "https://x.test/old",
        published=old,
    )
    _add(session_factory, "New", "stock market", "rss", "Wire", "https://x.test/new")
    recent = client.get("/api/news", params={"since": "24h"}).json()
    assert [r["title"] for r in recent["rows"]] == ["New"]
    nothing = client.get("/api/news", params={"q": "zzz-none"}).json()
    assert nothing["status"] == "ok" and nothing["rows"] == []
