"""Polymarket public market data adapter, read only (spec 05, D7/D7a/D7c, D37).

Implements :class:`~platform_data.interfaces.PredictionSource` (``markets``, ``prices``)
and :class:`~platform_data.interfaces.RateProbSource` (``fomc``) over the public,
unauthenticated read endpoints: Gamma discovery (``GET /markets``) and CLOB prices
(``GET /midpoint``). No trading, no order, wallet or auth endpoints, no credentials.

D37 (decided on #88, option 2): Adrian keeps this adapter for personal, read-only use
despite the Polymarket Terms of Service. The restrictions accepted are:

* Section 1 and 4.1 list restricted jurisdictions (including Alberta, British Columbia,
  Ontario and Quebec) and prohibit VPN circumvention. Access from a restricted location
  is the owner's responsibility and is not something this code checks.
* Section 4.2 prohibits scraping and data-extraction tools, and access to data
  "directly or through an API" for professional or market-data use without written
  agreement. This adapter is a personal, low-rate client of the documented public API.
* Section 4.2 prohibits redistribution and resale of the data. Values must not be
  republished, sold or passed to third parties.

Verified 2026-12-07 (``TERMS_CHECKED``):

* ToS effective 2026-08-11, at https://polymarket.com/tos (sections 1, 4.1, 4.2).
* Gamma base URL ``https://gamma-api.polymarket.com``; CLOB base URL
  ``https://clob.polymarket.com``.
* Rate limits (per IP, per 10 s, documented): Gamma ``/markets`` 300, CLOB ``/midpoint``
  1500. This adapter throttles client side to ``RATE_LIMIT`` (2 requests per second)
  through :class:`~platform_data.ratelimit.RateLimiter` and backs off on HTTP 429.
* Endpoints used: Gamma ``GET /markets`` (``active``, ``closed``, ``limit``, ``offset``)
  and CLOB ``GET /midpoint`` (``token_id``). The CLOB midpoint response shape is
  ``{"mid": "<decimal string>"}``.
* Geoblocked requests are expected to return HTTP 403, which maps to ``terms``.

Prices are decimal strings in [0, 1], stored as :class:`~decimal.Decimal` probabilities.
Every value carries provenance (``source``, ``retrieved_at``, ``as_of``). Failures
return ``Err(ProviderError)`` from :meth:`PolymarketSource.fetch`; the domain methods
return the same ``Err`` (D30) and never raise and never fake values.
"""

from __future__ import annotations

import json
import random
import re
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

from platform_data.provider import (
    ErrorKind,
    Observation,
    Payload,
    ProviderError,
    RateLimit,
    Request,
    values_of,
)
from platform_data.ratelimit import RateLimiter
from platform_data.result import Err, Ok, Result
from platform_data.retry import RetryPolicy, call_with_retry

TERMS_CHECKED = date(2026, 12, 7)
TERMS_URLS: tuple[str, ...] = (
    "https://polymarket.com/tos",
    "https://docs.polymarket.com/api-reference/rate-limits",
    "https://docs.polymarket.com/api-reference/geoblock",
)
GAMMA_BASE_URL = "https://gamma-api.polymarket.com"
CLOB_BASE_URL = "https://clob.polymarket.com"
USER_AGENT = "platform-data/0.0 (read-only market data)"
RATE_LIMIT = RateLimit(per_second=2.0)
PROVIDER_ID = "polymarket"
PAGE_LIMIT = 500
FED_EVENTS_PARAMS = {
    "tag_slug": "fed-rates",
    "active": "true",
    "closed": "false",
    "limit": "100",
}
MAX_PAGES = 20

_KIND_FOR_STATUS: Mapping[int, ErrorKind] = {
    404: ErrorKind.NOT_FOUND,
    429: ErrorKind.RATE_LIMITED,
    401: ErrorKind.TERMS,
    403: ErrorKind.TERMS,
}


class PolymarketSource:
    """Read-only Polymarket data (Gamma discovery, CLOB midpoints). Implements the
    prediction and rate-probability domain interfaces and the
    :class:`~platform_data.provider.Provider` contract."""

    id = PROVIDER_ID
    terms_checked = TERMS_CHECKED
    rate_limit = RATE_LIMIT

    def __init__(
        self,
        *,
        transport: httpx.BaseTransport | None = None,
        gamma_url: str = GAMMA_BASE_URL,
        clob_url: str = CLOB_BASE_URL,
        retry: RetryPolicy | None = None,
        limiter: RateLimiter | None = None,
        sleep: Callable[[float], None] = time.sleep,
        rng: random.Random | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
            # /events with limit above 50 is served gzip only (live check 2026-12-07).
            "Accept-Encoding": "gzip",
        }
        self._gamma = httpx.Client(
            base_url=gamma_url, transport=transport, timeout=10.0, headers=headers
        )
        self._clob = httpx.Client(
            base_url=clob_url, transport=transport, timeout=10.0, headers=headers
        )
        self._retry = retry or RetryPolicy()
        self._limiter = limiter or RateLimiter(RATE_LIMIT, sleep=sleep)
        self._sleep = sleep
        self._rng = rng or random.Random()
        self._clock = clock

    def close(self) -> None:
        self._gamma.close()
        self._clob.close()

    # ------------------------------------------------------------ Provider

    def fetch(self, request: Request) -> Result[Payload, ProviderError]:
        """Dispatch on ``request["op"]``: ``markets`` (optional ``filter``), ``prices``
        (needs ``token_ids``, comma separated) or ``fomc`` (needs ``meeting``)."""
        try:
            op = request.get("op", "")
            if op == "markets":
                values = self._markets(request.get("filter", ""))
            elif op == "prices":
                values = self._prices(_split(request.get("token_ids", "")))
            elif op == "fomc":
                values = self._fomc(request.get("meeting", ""))
            else:
                return Err(
                    ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, f"unknown op {op!r}")
                )
        except ProviderError as exc:
            return Err(exc)
        except Exception as exc:  # pragma: no cover - defensive boundary
            return Err(ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, repr(exc)))
        return Ok(Payload(values=tuple(values)))

    # ------------------------------------------------- domain interfaces

    def markets(self, filter: str) -> Result[Sequence[Observation], ProviderError]:
        """Open markets whose question contains ``filter`` (case insensitive). An empty
        filter returns every open market. Each value is the YES price."""
        return values_of(self.fetch({"op": "markets", "filter": filter}))

    def prices(
        self, market_ids: Sequence[str]
    ) -> Result[Sequence[Observation], ProviderError]:
        """CLOB midpoint for each outcome token id (``clobTokenIds`` in Gamma)."""
        return values_of(
            self.fetch({"op": "prices", "token_ids": ",".join(market_ids)})
        )

    def fomc(self, meeting: str) -> Result[Sequence[Observation], ProviderError]:
        """Open Fed-decision markets that mention ``meeting`` (for example
        ``December``). Each value is the YES price (the outcome's probability)."""
        return values_of(self.fetch({"op": "fomc", "meeting": meeting}))

    # --------------------------------------------------------- internals

    def _markets(self, text: str) -> list[Observation]:
        needle = text.casefold()
        return [
            self._yes_observation(m)
            for m in self._open_markets()
            if needle in _text_field(m, "question").casefold()
        ]

    def _prices(self, token_ids: list[str]) -> list[Observation]:
        today = self._clock().astimezone(UTC).date()
        out: list[Observation] = []
        for token_id in token_ids:
            body = self._get_json(self._clob, "/midpoint", {"token_id": token_id})
            value = _decimal(body.get("mid"))
            if value is None:
                raise ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, "missing mid")
            out.append(
                Observation(
                    source=PROVIDER_ID,
                    series=token_id,
                    as_of=today,
                    value=value,
                    retrieved_at=self._clock(),
                )
            )
        return out

    def _fomc(self, meeting: str) -> list[Observation]:
        month, year = _parse_meeting(meeting)
        events = _market_list(self._get_json(self._gamma, "/events", FED_EVENTS_PARAMS))
        matches: list[list[dict[str, Any]]] = []
        for event in events:
            title = event.get("title")
            if not isinstance(title, str):
                continue
            found = _FED_TITLE.match(title)
            if found is None or found.group(1)[:3].casefold() != month:
                continue
            markets = _market_list(event.get("markets"))
            if year is not None and _meeting_year(markets) != year:
                continue
            matches.append(markets)
        if not matches:
            raise ProviderError(
                PROVIDER_ID, ErrorKind.NOT_FOUND, f"no Fed decision event for {meeting}"
            )
        if len(matches) > 1:
            raise ProviderError(
                PROVIDER_ID,
                ErrorKind.BAD_DATA,
                f"ambiguous meeting {meeting!r}: pass the year",
            )
        return [self._yes_observation(m) for m in matches[0]]

    def _open_markets(self) -> list[dict[str, Any]]:
        collected: list[dict[str, Any]] = []
        for page in range(MAX_PAGES):
            params = {
                "active": "true",
                "closed": "false",
                "limit": str(PAGE_LIMIT),
                "offset": str(page * PAGE_LIMIT),
            }
            batch = _market_list(self._get_json(self._gamma, "/markets", params))
            collected.extend(batch)
            if len(batch) < PAGE_LIMIT:
                return collected
        raise ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, "page limit exceeded")

    def _get_json(
        self, client: httpx.Client, path: str, params: Mapping[str, str]
    ) -> Any:
        def attempt() -> Result[Any, ProviderError]:
            return self._get_once(client, path, params)

        result = call_with_retry(attempt, self._retry, sleep=self._sleep, rng=self._rng)
        if isinstance(result, Ok):
            return result.value
        raise result.error

    def _get_once(
        self, client: httpx.Client, path: str, params: Mapping[str, str]
    ) -> Result[Any, ProviderError]:
        self._limiter.acquire()
        try:
            response = client.get(path, params=dict(params))
        except httpx.HTTPError as exc:
            return Err(ProviderError(PROVIDER_ID, ErrorKind.UNAVAILABLE, str(exc)))
        status = response.status_code
        if status >= 500:
            return Err(
                ProviderError(PROVIDER_ID, ErrorKind.UNAVAILABLE, f"HTTP {status}")
            )
        if status != 200:
            kind = _KIND_FOR_STATUS.get(status, ErrorKind.BAD_DATA)
            return Err(ProviderError(PROVIDER_ID, kind, f"HTTP {status}"))
        try:
            body = response.json()
        except ValueError:
            return Err(ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, "invalid JSON"))
        if not isinstance(body, (dict, list)):
            return Err(
                ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, "unexpected body")
            )
        return Ok(body)

    def _yes_observation(self, market: Mapping[str, Any]) -> Observation:
        outcomes = _json_list(market, "outcomes")
        prices = _json_list(market, "outcomePrices")
        if len(outcomes) != len(prices):
            raise ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, "outcome mismatch")
        try:
            yes = outcomes.index("Yes")
        except ValueError as exc:
            raise ProviderError(
                PROVIDER_ID, ErrorKind.BAD_DATA, "no Yes outcome"
            ) from exc
        flags: set[str] = set()
        if market.get("closed") is True:
            flags.add("closed")
        volume = _decimal(market.get("volume"))
        if volume is not None and volume == 0:
            flags.add("no_trades")
        return Observation(
            source=PROVIDER_ID,
            series=_text_field(market, "slug"),
            as_of=_end_date(market),
            value=_decimal(prices[yes]),
            retrieved_at=self._clock(),
            flags=frozenset(flags),
        )


# ---------------------------------------------------------------- helpers


_MONTHS = frozenset(
    {"jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"}
)
_MEETING = re.compile(r"^([A-Za-z]+)\.?(?:\s+(\d{4}))?$")
_FED_TITLE = re.compile(r"^Fed Decision in ([A-Za-z]+)\?$")
_MEETING_YEAR = re.compile(r"\b(\d{4}) meeting\b")


def _parse_meeting(meeting: str) -> tuple[str, str | None]:
    """Split ``December`` or ``December 2026`` into a three letter month and an
    optional year. Anything else is bad data."""
    found = _MEETING.match(meeting.strip())
    if found is None or found.group(1)[:3].casefold() not in _MONTHS:
        raise ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, f"bad meeting {meeting!r}")
    return found.group(1)[:3].casefold(), found.group(2)


def _meeting_year(markets: Sequence[Mapping[str, Any]]) -> str:
    """Year in an outcome question such as 'after the December 2026 meeting'."""
    question = _text_field(markets[0], "question") if markets else ""
    found = _MEETING_YEAR.search(question)
    if found is None:
        raise ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, "no meeting year")
    return found.group(1)


def _split(raw: str) -> list[str]:
    return [t for t in (part.strip() for part in raw.split(",")) if t]


def _market_list(body: Any) -> list[dict[str, Any]]:
    if not isinstance(body, list) or not all(isinstance(m, dict) for m in body):
        raise ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, "expected a market list")
    return body


def _text_field(market: Mapping[str, Any], key: str) -> str:
    value = market.get(key)
    if not isinstance(value, str) or not value:
        raise ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, f"missing {key}")
    return value


def _json_list(market: Mapping[str, Any], key: str) -> list[Any]:
    raw = market.get(key)
    try:
        value = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError as exc:
        raise ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, f"bad {key}") from exc
    if not isinstance(value, list) or not value:
        raise ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, f"missing {key}")
    return value


def _decimal(raw: Any) -> Decimal | None:
    if raw is None or raw == "":
        return None
    try:
        value = Decimal(str(raw))
    except InvalidOperation as exc:
        raise ProviderError(
            PROVIDER_ID, ErrorKind.BAD_DATA, f"bad number {raw!r}"
        ) from exc
    if not value.is_finite():
        raise ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, f"bad number {raw!r}")
    return value


def _end_date(market: Mapping[str, Any]) -> date:
    raw = market.get("endDate")
    if not isinstance(raw, str):
        raise ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, "missing endDate")
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(UTC).date()
    except ValueError as exc:
        raise ProviderError(
            PROVIDER_ID, ErrorKind.BAD_DATA, f"bad endDate {raw!r}"
        ) from exc
