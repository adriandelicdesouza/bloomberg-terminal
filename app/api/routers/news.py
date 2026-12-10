"""GET /api/news: live headlines for the NEWS page (#151). Nothing is stored.

The API asks the news adapters in packages/data (GDELT and RSS) when the page loads.
Each answer is cached in memory for five minutes (the page's stale time). Headlines are
never written to the database. A source that fails is reported in sources_status with
its reason.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import threading
import time
from typing import Any, Literal

from fastapi import APIRouter, Query, Request
from platform_data.adapters.news import GdeltNewsSource, RssNewsSource
from platform_data.result import Err
from platform_data.retry import RetryPolicy
from sqlalchemy import text

from app.api.deps import get_session

router = APIRouter(prefix="/api/news", tags=["news"])

CACHE_S = 300.0
# After a 429, a source is not called again for this long (its limit is per window).
RATE_LIMIT_COOLDOWN_S = 900.0
_cooldown: dict[str, tuple[float, str]] = {}
DEFAULT_QUERIES = "stock market,federal reserve"
FEED = {"gdelt": "GDELT", "rss": "RSS"}
SINCE = {
    "24h": dt.timedelta(hours=24),
    "7d": dt.timedelta(days=7),
    "30d": dt.timedelta(days=30),
}
_cache: dict[tuple, tuple[float, dict[str, Any]]] = {}
_lock = threading.Lock()


def _sources():
    import httpx

    client = httpx.Client(timeout=4.0)  # a page load must answer quickly
    # One attempt per source: a page load must not wait out the adapters' backoff (GDELT
    # answers 429 when busy). The failure is reported with its reason, and cached.
    once = RetryPolicy(attempts=1)
    return [GdeltNewsSource(client, retry=once), RssNewsSource(client, retry=once)]


def _known_symbols(request: Request) -> set[str]:
    """Active equity and ETF symbols; empty when the database is down (no tags)."""
    gen = get_session(request)
    try:
        session = next(gen)
        rows = session.execute(
            text(
                "SELECT display_symbol FROM ref.instruments "
                "WHERE is_active AND kind IN ('equity', 'etf')"
            )
        ).all()
    except Exception:
        return set()
    finally:
        gen.close()
    return {r[0].upper() for r in rows}


def tag_tickers(title: str, symbols: set[str]) -> list[str]:
    """Symbols that appear in the headline as whole words."""
    found = []
    for sym in sorted(symbols):
        if re.search(rf"(?<![A-Za-z0-9]){re.escape(sym)}(?![A-Za-z0-9])", title):
            found.append(sym)
    return found


def _queries(q: str | None, instrument: str | None) -> list[str]:
    if q and q.strip():
        return [q.strip()]
    if instrument and instrument.strip():
        return [instrument.strip().upper()]
    raw = os.environ.get("NEWS_QUERIES", DEFAULT_QUERIES)
    return [x.strip() for x in raw.split(",") if x.strip()]


def _collect(queries: list[str], since: dt.date, only: str | None) -> dict[str, Any]:
    rows: dict[str, dict[str, Any]] = {}
    status: dict[str, dict[str, Any]] = {}
    for source in _sources():
        if only and source.id != only:
            continue
        label = FEED.get(source.id, source.id)
        cooling = _cooldown.get(source.id)
        if cooling and time.monotonic() < cooling[0]:
            status[label] = {"ok": False, "reason": cooling[1]}
            continue
        # The RSS feed is fixed and ignores the query: fetch it once, filter below.
        calls = [queries[0]] if source.id == "rss" else queries
        for query in calls:
            result = source.headlines(query, since)
            if isinstance(result, Err):
                reason = result.error.message
                if "429" in reason:
                    msg = "rate limited by the provider; trying again in 15 minutes"
                    _cooldown[source.id] = (
                        time.monotonic() + RATE_LIMIT_COOLDOWN_S,
                        msg,
                    )
                    reason = msg
                status[label] = {"ok": False, "reason": reason}
                break
            status.setdefault(label, {"ok": True, "reason": None})
            for h in result.value:
                if source.id == "rss" and not any(
                    q.lower() in h.title.lower() for q in queries
                ):
                    continue  # keep only the items that match one of the queries
                rows.setdefault(
                    h.link,
                    {
                        "published_at": h.published.isoformat(),
                        "title": h.title,
                        "link": h.link,
                        "source_name": h.source,
                        "feed": label,
                        "tickers": [],
                    },
                )
    ordered = sorted(rows.values(), key=lambda r: r["published_at"], reverse=True)
    return {"rows": ordered, "sources_status": status}


@router.get("")
def news(
    request: Request,
    q: str | None = Query(default=None, max_length=120),
    instrument: str | None = Query(default=None, max_length=20),
    source: Literal["gdelt", "rss"] | None = None,
    since: Literal["24h", "7d", "30d"] = "7d",
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    queries = _queries(q, instrument)
    start = (dt.datetime.now(dt.UTC) - SINCE[since]).date()
    key = (tuple(queries), start.isoformat(), source)
    now = time.monotonic()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < CACHE_S:
            data = hit[1]
        else:
            data = _collect(queries, start, source)
            _cache[key] = (now, data)
    symbols = _known_symbols(request)
    rows = [
        {**r, "tickers": tag_tickers(r["title"], symbols)} for r in data["rows"][:limit]
    ]
    statuses = data["sources_status"]
    if statuses and all(not s["ok"] for s in statuses.values()):
        reason = "; ".join(f"{k}: {v['reason']}" for k, v in statuses.items())
        return {
            "status": "unavailable",
            "reason": reason,
            "rows": [],
            "sources_status": statuses,
            "as_of": None,
        }
    return {
        "status": "ok",
        "rows": rows,
        "sources_status": {
            k: {"ok": v["ok"], "reason": v["reason"]} for k, v in statuses.items()
        },
        "as_of": dt.datetime.now(dt.UTC).isoformat(),
    }
