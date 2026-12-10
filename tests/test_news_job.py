"""news_refresh (#151): one row per link; a failing source fails the run.

Needs PF_TEST_DATABASE_URL. The sources are fakes: no request is made.
"""

from __future__ import annotations

import datetime as dt
import os
from types import SimpleNamespace

import psycopg
import pytest
from platform_data.provider import ErrorKind, ProviderError
from platform_data.result import Err, Ok

from app.worker import news
from tests.db_reset import reset_database

DB_URL = os.environ.get("PF_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB_URL, reason="needs PF_TEST_DATABASE_URL")
NOW = dt.datetime(2026, 12, 10, 12, 0, tzinfo=dt.UTC)


@pytest.fixture
def conn(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", DB_URL)
    reset_database(DB_URL)
    c = psycopg.connect(DB_URL.replace("postgresql+psycopg://", "postgresql://"))
    yield c
    c.close()


class FakeSource:
    def __init__(
        self, provider: str, items: dict[str, list] | None = None, error: bool = False
    ):
        self.provider = provider
        self.items = items or {}
        self.error = error

    def headlines(self, query, since):
        if self.error:
            return Err(ProviderError(self.provider, ErrorKind.UNAVAILABLE, "HTTP 503"))
        return Ok(self.items.get(query, []))


def _item(provider: str, title: str, link: str):
    return SimpleNamespace(
        provider=provider,
        source="Example Wire",
        title=title,
        link=link,
        published=NOW,
        retrieved_at=NOW,
    )


def _count(conn) -> int:
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM source.news_headlines")
        return cur.fetchone()[0]


def test_new_links_are_stored_and_repeats_are_not(conn) -> None:
    src = FakeSource(
        "gdelt", {"stock market": [_item("gdelt", "A", "https://x.test/a")]}
    )
    first = news.refresh(conn, [src], ["stock market"], NOW.date())
    again = news.refresh(conn, [src], ["stock market"], NOW.date())
    assert first["new"] == 1 and again["new"] == 0
    assert _count(conn) == 1


def test_a_failing_source_fails_the_run(conn) -> None:
    bad = FakeSource("rss", error=True)
    with pytest.raises(RuntimeError, match="news request"):
        news.refresh(conn, [bad], ["stock market"], NOW.date())


def test_empty_query_list_is_refused() -> None:
    with pytest.raises(ValueError):
        news.queries_from_env({"NEWS_QUERIES": " , "})


def test_default_queries_when_unset() -> None:
    assert news.queries_from_env({}) == ["stock market", "federal reserve"]
