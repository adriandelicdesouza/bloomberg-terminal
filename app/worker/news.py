"""news_refresh: stores GDELT and RSS headlines for the NEWS page (#151).

For each query (NEWS_QUERIES, comma-separated) it asks the news sources for headlines in
the last few days and stores the new ones, keyed by link. Nothing is fetched by the API.
A source that fails fails the run: an outage is never recorded as success.
"""

from __future__ import annotations

import datetime as dt
import os
from collections.abc import Mapping, Sequence
from typing import Any

import httpx
import psycopg
from platform_data.adapters.news import GdeltNewsSource, RssNewsSource
from platform_data.provider import ProviderError
from platform_data.result import Err

from app.worker.config import conninfo
from app.worker.jobs import Job, register, slot_key

NAME = "news_refresh"
LOOKBACK_DAYS = 3
DEFAULT_QUERIES = "stock market,federal reserve"

INSERT = """
INSERT INTO source.news_headlines
    (provider, source, query, title, link, published, retrieved_at)
VALUES (%s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (link) DO NOTHING
"""


def queries_from_env(env: Mapping[str, str]) -> list[str]:
    raw = env.get("NEWS_QUERIES", DEFAULT_QUERIES)
    out = [q.strip() for q in raw.split(",") if q.strip()]
    if not out:
        raise ValueError("NEWS_QUERIES is empty")
    return out


def refresh(
    conn: psycopg.Connection,
    sources: Sequence[Any],
    queries: Sequence[str],
    today: dt.date,
) -> dict[str, int]:
    since = today - dt.timedelta(days=LOOKBACK_DAYS)
    counts = {"fetched": 0, "new": 0, "failed_requests": 0}
    failures: list[ProviderError] = []
    for source in sources:
        for query in queries:
            result = source.headlines(query, since)
            if isinstance(result, Err):
                counts["failed_requests"] += 1
                failures.append(result.error)
                continue
            with conn.cursor() as cur:
                for h in result.value:
                    counts["fetched"] += 1
                    cur.execute(
                        INSERT,
                        (
                            h.provider,
                            h.source,
                            query,
                            h.title,
                            h.link,
                            h.published,
                            h.retrieved_at,
                        ),
                    )
                    counts["new"] += cur.rowcount
    conn.commit()
    if failures:
        first = failures[0]
        raise RuntimeError(
            f"{len(failures)} news request(s) failed; first: {first.message}"
        )
    return counts


def _job(params: Mapping[str, Any]) -> Mapping[str, int]:
    queries = queries_from_env(os.environ)
    client = httpx.Client(timeout=30.0)
    sources = [GdeltNewsSource(client), RssNewsSource(client)]
    try:
        with psycopg.connect(conninfo()) as conn:
            return refresh(conn, sources, queries, dt.datetime.now(dt.UTC).date())
    finally:
        client.close()


register(Job(NAME, _job, slot_key(NAME, "hour")))
