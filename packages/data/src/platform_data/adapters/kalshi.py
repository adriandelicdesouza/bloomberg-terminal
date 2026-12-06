"""Kalshi public market data adapter, read only (spec 05 per-source notes, D7/D7a/D7c).

Implements :class:`~platform_data.interfaces.PredictionSource` (``markets``, ``prices``)
and :class:`~platform_data.interfaces.RateProbSource` (``fomc``) over the public,
unauthenticated REST market-data endpoints. No trading, no order or portfolio endpoints,
no credentials.

Verified 2026-12-06 (``TERMS_CHECKED``):

* Base URL ``https://external-api.kalshi.com/trade-api/v2``.
* Endpoints used: ``GET /markets`` (``status``, ``series_ticker``, ``event_ticker``,
  ``tickers``, ``limit``, ``cursor``) and ``GET /markets/{ticker}`` (404 for unknown).
* Terms: ``TERMS_URLS``. The Developer Agreement text could not be retrieved during the
  check; the public docs describe unauthenticated market-data access and set no
  prohibition on it. Re-check before relying on this adapter beyond personal research.
* Rate limit: unauthenticated requests are "subject to separate limits" with no numbers
  published. This adapter uses ``RATE_LIMIT`` (1 request per second, client side) and
  backs off on HTTP 429 through the shared retry policy.
* Responses are cached by Kalshi for a few seconds, so prices can lag the exchange.

Prices are dollar strings on Kalshi (``last_price_dollars``); they are stored as
:class:`~decimal.Decimal` probabilities in [0, 1]. Every value carries provenance
(``source``, ``retrieved_at``, ``as_of`` from the market close date). Failures return
``Err(ProviderError)`` from :meth:`KalshiSource.fetch`; the domain methods raise
:class:`~platform_data.provider.ProviderError` instead of ever returning fake values,
because their Protocol signatures return plain sequences. Raw archiving is not wired
yet, so ``Payload.raw_ref`` is ``None``.
"""

from __future__ import annotations

import random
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
)
from platform_data.result import Err, Ok, Result
from platform_data.retry import RetryPolicy, call_with_retry

TERMS_CHECKED = date(2026, 12, 6)
TERMS_URLS: tuple[str, ...] = (
    "https://docs.kalshi.com/getting_started/terms",
    "https://docs.kalshi.com/getting_started/rate_limits",
    "https://docs.kalshi.com/api-reference/market/get-markets",
)
BASE_URL = "https://external-api.kalshi.com/trade-api/v2"
USER_AGENT = "platform-data/0.0 (read-only market data)"
RATE_LIMIT = RateLimit(per_second=1.0)
PROVIDER_ID = "kalshi"
PAGE_LIMIT = 1000
TICKER_CHUNK = 50
OPEN_STATUSES = frozenset({"active", "open"})

_KIND_FOR_STATUS: Mapping[int, ErrorKind] = {
    404: ErrorKind.NOT_FOUND,
    429: ErrorKind.RATE_LIMITED,
    401: ErrorKind.TERMS,
    403: ErrorKind.TERMS,
}


class KalshiSource:
    """Read-only Kalshi market data. Implements the prediction and rate-probability
    domain interfaces and the :class:`~platform_data.provider.Provider` contract."""

    id = PROVIDER_ID
    terms_checked = TERMS_CHECKED
    rate_limit = RATE_LIMIT

    def __init__(
        self,
        *,
        transport: httpx.BaseTransport | None = None,
        base_url: str = BASE_URL,
        retry: RetryPolicy | None = None,
        sleep: Callable[[float], None] = time.sleep,
        rng: random.Random | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._client = httpx.Client(
            base_url=base_url,
            transport=transport,
            timeout=10.0,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        )
        self._retry = retry or RetryPolicy()
        self._sleep = sleep
        self._rng = rng or random.Random()
        self._clock = clock
        self._next_request_at = 0.0
        self._monotonic = time.monotonic

    def close(self) -> None:
        self._client.close()

    # ------------------------------------------------------------ Provider

    def fetch(self, request: Request) -> Result[Payload, ProviderError]:
        """Dispatch on ``request["op"]``: ``markets`` (needs ``series``), ``prices``
        (needs ``tickers``, comma separated) or ``fomc`` (needs ``meeting``)."""
        try:
            op = request.get("op", "")
            if op == "markets":
                values = self._markets(request.get("series", ""))
            elif op == "prices":
                values = self._prices(_split(request.get("tickers", "")))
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

    def markets(self, filter: str) -> Sequence[Observation]:
        """Open markets in series ``filter`` (for example ``KXFED``)."""
        return self._unwrap(self.fetch({"op": "markets", "series": filter}))

    def prices(self, market_ids: Sequence[str]) -> Sequence[Observation]:
        """Last traded YES price for each market ticker."""
        return self._unwrap(
            self.fetch({"op": "prices", "tickers": ",".join(market_ids)})
        )

    def fomc(self, meeting: str) -> Sequence[Observation]:
        """Fed funds rate-threshold markets for one meeting event (for example
        ``KXFED-26DEC``). Each value is the YES price, read as the probability that the
        rate is above that threshold."""
        return self._unwrap(self.fetch({"op": "fomc", "meeting": meeting}))

    # --------------------------------------------------------- internals

    def _unwrap(self, result: Result[Payload, ProviderError]) -> Sequence[Observation]:
        if isinstance(result, Ok):
            return result.value.values
        raise result.error

    def _markets(self, series: str) -> list[Observation]:
        params: dict[str, str] = {"status": "open", "limit": str(PAGE_LIMIT)}
        if series:
            params["series_ticker"] = series
        return [self._observation(m) for m in self._paged_markets(params)]

    def _prices(self, tickers: list[str]) -> list[Observation]:
        out: list[Observation] = []
        for start in range(0, len(tickers), TICKER_CHUNK):
            chunk = tickers[start : start + TICKER_CHUNK]
            body = self._get_json("/markets", {"tickers": ",".join(chunk)})
            out.extend(self._observation(m) for m in _market_list(body))
        return out

    def _fomc(self, meeting: str) -> list[Observation]:
        if not meeting:
            raise ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, "meeting is required")
        body = self._get_json("/markets", {"event_ticker": meeting})
        markets = _market_list(body)
        if not markets:
            raise ProviderError(PROVIDER_ID, ErrorKind.NOT_FOUND, f"no event {meeting}")
        return [self._observation(m) for m in markets]

    def _paged_markets(self, params: dict[str, str]) -> list[dict[str, Any]]:
        collected: list[dict[str, Any]] = []
        cursor = ""
        seen: set[str] = set()
        while True:
            query = dict(params)
            if cursor:
                query["cursor"] = cursor
            body = self._get_json("/markets", query)
            collected.extend(_market_list(body))
            cursor = body.get("cursor") or ""
            if not cursor:
                return collected
            if cursor in seen:
                raise ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, "cursor repeated")
            seen.add(cursor)

    def _get_json(self, path: str, params: Mapping[str, str]) -> dict[str, Any]:
        def attempt() -> Result[dict[str, Any], ProviderError]:
            return self._get_once(path, params)

        result = call_with_retry(attempt, self._retry, sleep=self._sleep, rng=self._rng)
        if isinstance(result, Ok):
            return result.value
        raise result.error

    def _get_once(
        self, path: str, params: Mapping[str, str]
    ) -> Result[dict[str, Any], ProviderError]:
        self._throttle()
        try:
            response = self._client.get(path, params=dict(params))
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
        if not isinstance(body, dict):
            return Err(ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, "not an object"))
        return Ok(body)

    def _throttle(self) -> None:
        now = self._monotonic()
        if now < self._next_request_at:
            self._sleep(self._next_request_at - now)
            now = self._next_request_at
        self._next_request_at = now + 1.0 / RATE_LIMIT.per_second

    def _observation(self, market: Mapping[str, Any]) -> Observation:
        ticker = _text(market, "ticker")
        status = _text(market, "status")
        flags: set[str] = set()
        if status not in OPEN_STATUSES:
            flags.add(f"status:{status}")
        if _decimal(market.get("volume_fp")) in (None, Decimal(0)):
            flags.add("no_trades")
        return Observation(
            source=PROVIDER_ID,
            series=ticker,
            as_of=_close_date(market),
            value=_decimal(market.get("last_price_dollars")),
            retrieved_at=self._clock(),
            flags=frozenset(flags),
        )


# ---------------------------------------------------------------- helpers


def _split(raw: str) -> list[str]:
    return [t for t in (part.strip() for part in raw.split(",")) if t]


def _market_list(body: Mapping[str, Any]) -> list[dict[str, Any]]:
    markets = body.get("markets")
    if not isinstance(markets, list) or not all(isinstance(m, dict) for m in markets):
        raise ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, "missing markets list")
    return markets


def _text(market: Mapping[str, Any], key: str) -> str:
    value = market.get(key)
    if not isinstance(value, str) or not value:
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


def _close_date(market: Mapping[str, Any]) -> date:
    raw = market.get("close_time")
    if not isinstance(raw, str):
        raise ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, "missing close_time")
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone(UTC).date()
    except ValueError as exc:
        raise ProviderError(
            PROVIDER_ID, ErrorKind.BAD_DATA, f"bad close_time {raw!r}"
        ) from exc
