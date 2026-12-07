"""News headline adapters: GDELT DOC 2.0 and Yahoo Finance RSS (spec 05 ``NewsSource``).

Terms checked: 2026-12-06.

- GDELT DOC 2.0 API, ``https://api.gdeltproject.org/api/v2/doc/doc``. GDELT states its
  datasets are free for unrestricted use, provided any use or redistribution cites the
  GDELT Project and links to https://www.gdeltproject.org. Its server asks for one
  request every 5 seconds (HTTP 429 with a plain-text message). Rate limit used:
  0.2 req/s. Sources: https://www.gdeltproject.org/about.html (terms and citation),
  https://blog.gdeltproject.org/ (rate-limit notice seen in the 429 response body).
- Yahoo Finance RSS, ``https://feeds.finance.yahoo.com/rss/2.0/headline``. Yahoo's
  Terms of Service section 2(o) permits display of RSS feed content as provided, without
  modification, with attribution to the source and link, and no advertising; Yahoo may
  discontinue a feed at any time. Section 2(d)(9) forbids automated collection from the
  Services without prior permission. The RSS-specific clause is read as the permission
  for this feed. Only title, link, source, publish time and the article link are
  kept; no article bodies or descriptions. Rate limit used: 0.5 req/s. Source:
  https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html
  The ``rssindex`` URL carried in the backend (``finance.yahoo.com/news/rssindex``)
  returned HTTP 404 on 2026-12-06 and is not used.
- Google News RSS (``news.google.com/rss/search``) is DROPPED. Its robots.txt has
  ``User-agent: *`` / ``Disallow: /``, which covers ``/rss``, and Google's Terms
  prohibit automated access in violation of machine-readable instructions.
  Restoring it needs an owner decision.

Both sources return :class:`Headline` values rather than :class:`Observation` rows:
an Observation holds a Decimal value and no text, so headline text would be lost.
Provenance (``provider``, ``source``, ``retrieved_at``, ``published``) is carried on
each Headline. Article bodies are never fetched or stored.

Requests: ``fetch(request)`` where ``request`` is a mapping. GDELT requires ``query``;
both accept ``since`` (ISO date, UTC) to drop older items. Errors map to
:class:`~platform_data.provider.ErrorKind` (429 -> rate_limited, 5xx and transport ->
unavailable, 401/403 -> terms, 404 or no articles -> not_found, unparseable ->
bad_data).
"""

from __future__ import annotations

import json
import random
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from platform_data.provider import ErrorKind, ProviderError, RateLimit, Request
from platform_data.ratelimit import RateLimiter
from platform_data.records import Headline
from platform_data.result import Err, Ok, Result
from platform_data.retry import RetryPolicy, call_with_retry

TERMS_CHECKED = date(2026, 12, 6)
TERMS_URLS: tuple[str, ...] = (
    "https://www.gdeltproject.org/about.html",
    "https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html",
    "https://news.google.com/robots.txt",
)

USER_AGENT = "platform-data/0.0.0 (personal research; contact not configured)"
TIMEOUT_SECONDS = 15.0

GDELT_URL = "https://api.gdeltproject.org/api/v2/doc/doc"
GDELT_MAX_RECORDS = 50
GDELT_RATE = RateLimit(per_second=0.2)  # one request every 5 seconds

YAHOO_FEEDS: tuple[tuple[str, str], ...] = (
    (
        "Yahoo Finance",
        "https://feeds.finance.yahoo.com/rss/2.0/headline?s=%5EGSPC&region=US&lang=en-US",
    ),
)
RSS_RATE = RateLimit(per_second=0.5)
_DEFAULT_RETRY = RetryPolicy()


def _classify(provider: str, response: httpx.Response) -> Result[bytes, ProviderError]:
    code = response.status_code
    if code == 200:
        return Ok(response.content)
    if code == 429:
        kind, msg = ErrorKind.RATE_LIMITED, "HTTP 429"
    elif code in (401, 403):
        kind, msg = ErrorKind.TERMS, f"HTTP {code}: access refused"
    elif code == 404:
        kind, msg = ErrorKind.NOT_FOUND, "HTTP 404"
    else:  # 5xx and anything unexpected: transient
        kind, msg = ErrorKind.UNAVAILABLE, f"HTTP {code}"
    return Err(ProviderError(provider, kind, msg))


class _HttpNewsSource:
    """Shared transport: one rate limiter per provider, retries via call_with_retry."""

    id: str
    terms_checked: date = TERMS_CHECKED
    rate_limit: RateLimit

    def __init__(
        self,
        client: httpx.Client,
        *,
        retry: RetryPolicy = _DEFAULT_RETRY,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        rng: random.Random | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._client = client
        self._retry = retry
        self._sleep = sleep
        self._rng = rng or random.Random()
        self._now = now
        self._limiter = RateLimiter(self.rate_limit, clock=clock, sleep=sleep)

    def _get(
        self, url: str, params: Mapping[str, str] | None = None
    ) -> Result[bytes, ProviderError]:
        def once() -> Result[bytes, ProviderError]:
            self._limiter.acquire()
            try:
                response = self._client.get(
                    url,
                    params=params,
                    headers={"User-Agent": USER_AGENT},
                    timeout=TIMEOUT_SECONDS,
                )
            except httpx.HTTPError as exc:
                return Err(
                    ProviderError(self.id, ErrorKind.UNAVAILABLE, type(exc).__name__)
                )
            return _classify(self.id, response)

        return call_with_retry(once, self._retry, sleep=self._sleep, rng=self._rng)

    def fetch(self, request: Request) -> Result[tuple[Headline, ...], ProviderError]:
        raise NotImplementedError

    def headlines(
        self, query: str, since: date
    ) -> Result[Sequence[Headline], ProviderError]:
        """``NewsSource.headlines`` (D30). Never raises: any failure is returned as Err.

        ``since`` drops items published before that UTC date. The Yahoo RSS feed is a
        fixed feed, so it ignores ``query``; GDELT searches on it.
        """
        try:
            return self.fetch({"query": query, "since": since.isoformat()})
        except Exception as exc:  # protocol: never raise past the public boundary
            return Err(
                ProviderError(
                    self.id, ErrorKind.BAD_DATA, f"unexpected {type(exc).__name__}"
                )
            )


def _since_filter(since: str | None) -> datetime | None:
    if not since:
        return None
    return datetime.combine(date.fromisoformat(since), datetime.min.time(), tzinfo=UTC)


class GdeltNewsSource(_HttpNewsSource):
    """GDELT DOC 2.0 ``ArtList`` search. Keys: ``query`` (required), ``since``."""

    id = "gdelt"
    rate_limit = GDELT_RATE

    def fetch(self, request: Request) -> Result[tuple[Headline, ...], ProviderError]:
        query = request["query"]  # caller error if missing: raised, not returned
        params: dict[str, str] = {
            "query": query,
            "mode": "ArtList",
            "format": "json",
            "sort": "DateDesc",
            "maxrecords": str(GDELT_MAX_RECORDS),
        }
        since = _since_filter(request.get("since"))
        if since is not None:
            params["startdatetime"] = since.strftime("%Y%m%d%H%M%S")
        raw = self._get(GDELT_URL, params)
        if isinstance(raw, Err):
            return raw
        return self._parse(raw.value, since)

    def _parse(
        self, body: bytes, since: datetime | None
    ) -> Result[tuple[Headline, ...], ProviderError]:
        retrieved = self._now()
        try:
            data: Any = json.loads(body)
        except ValueError:
            return Err(
                ProviderError(self.id, ErrorKind.BAD_DATA, "response is not JSON")
            )
        if not isinstance(data, dict) or not isinstance(data.get("articles"), list):
            return Err(ProviderError(self.id, ErrorKind.BAD_DATA, "no articles list"))
        articles: list[Any] = data["articles"]
        if not articles:
            return Err(
                ProviderError(self.id, ErrorKind.NOT_FOUND, "no articles for query")
            )
        out: list[Headline] = []
        for art in articles:
            try:
                published = datetime.strptime(
                    art["seendate"], "%Y%m%dT%H%M%SZ"
                ).replace(tzinfo=UTC)
                title = str(art["title"]).strip()
                link = str(art["url"]).strip()
                source = str(art.get("domain") or "").strip()
            except (KeyError, TypeError, ValueError):
                continue  # one malformed row is skipped; the rest are kept
            if not title or not link:
                continue
            if since is not None and published < since:
                continue
            out.append(
                Headline(self.id, source or self.id, title, link, published, retrieved)
            )
        if not out and since is None:
            return Err(
                ProviderError(self.id, ErrorKind.BAD_DATA, "no article rows parsed")
            )
        return Ok(tuple(out))


class RssNewsSource(_HttpNewsSource):
    """Existing RSS headline feeds (RSS 2.0 ``channel/item``). Key: ``since``."""

    id = "rss"
    rate_limit = RSS_RATE

    def __init__(
        self,
        client: httpx.Client,
        *,
        feeds: tuple[tuple[str, str], ...] = YAHOO_FEEDS,
        **kwargs: Any,
    ) -> None:
        super().__init__(client, **kwargs)
        self._feeds = feeds

    def fetch(self, request: Request) -> Result[tuple[Headline, ...], ProviderError]:
        since = _since_filter(request.get("since"))
        collected: list[Headline] = []
        last_err: Err[ProviderError] | None = None
        for feed_name, url in self._feeds:
            raw = self._get(url)
            if isinstance(raw, Err):
                last_err = raw
                continue
            parsed = self._parse(raw.value, feed_name, since)
            if isinstance(parsed, Err):
                last_err = parsed
                continue
            collected.extend(parsed.value)
        if collected or last_err is None:
            return Ok(tuple(collected))
        return last_err

    def _parse(
        self, body: bytes, feed_name: str, since: datetime | None
    ) -> Result[tuple[Headline, ...], ProviderError]:
        retrieved = self._now()
        try:
            root = ET.fromstring(body)
        except ET.ParseError:
            return Err(
                ProviderError(self.id, ErrorKind.BAD_DATA, f"{feed_name}: not XML")
            )
        if root.tag != "rss" or root.find("channel") is None:
            return Err(
                ProviderError(
                    self.id, ErrorKind.BAD_DATA, f"{feed_name}: not an RSS channel"
                )
            )
        items = root.findall("./channel/item")
        out: list[Headline] = []
        usable = 0  # rows with a title, link and date, before the ``since`` filter
        for item in items:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            try:
                published = parsedate_to_datetime(item.findtext("pubDate") or "")
            except (TypeError, ValueError):
                continue
            if published.tzinfo is None:
                published = published.replace(tzinfo=UTC)
            if not title or not link:
                continue
            usable += 1
            if since is not None and published < since:
                continue
            src_el = item.find("source")
            source = (
                (src_el.text or "").strip()
                if src_el is not None and src_el.text
                else feed_name
            )
            out.append(
                Headline(
                    self.id, source, title, link, published.astimezone(UTC), retrieved
                )
            )
        if items and usable == 0:
            return Err(
                ProviderError(
                    self.id, ErrorKind.BAD_DATA, f"{feed_name}: no usable items"
                )
            )
        return Ok(tuple(out))
