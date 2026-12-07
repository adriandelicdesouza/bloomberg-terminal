# ruff: noqa: E501  (long source URLs in the terms docstring)
"""EIA Open Data API v2 adapter (spec 05 economics layer, D7 / D7a / D7c, issue #82).

Implements :class:`platform_data.interfaces.SeriesSource` for EIA v2 route data.

Terms and endpoints checked 2026-12-07 (``TERMS_CHECKED``):

- Data endpoint (https://www.eia.gov/opendata/documentation.php): base
  ``https://api.eia.gov/v2/``, route, then ``/data/`` with ``api_key``, ``data[]``,
  ``facets[NAME][]``, ``start``/``end``, ``offset`` and ``length``. Responses are JSON with
  values as strings. Errors come back as HTTP error codes with an ``error`` field.
- Terms (https://www.eia.gov/opendata/ and https://www.eia.gov/about/copyrights_reuse.php):
  registration and the API Terms of Service are required. EIA data is free and reusable
  with attribution as U.S. government publications.
- Rate limits: the documentation says per-second and per-hour throttles apply, with no
  numbers given. Exceeding them suspends the key. The client uses one request per second
  (our conservative choice). A 429 maps to ``rate_limited``.
- The API key is read from the environment by the caller (``EIA_API_KEY``, see
  :func:`api_key_from_env`). It is never stored in this module, and it is never copied
  into error messages.

Series ids are ``EIA:{route}/{series}``, for example
``EIA:natural-gas/pri/fut/NG.RNGC1.D``. The series facet name is taken to be ``series``;
verify it for each route before registering the series.

Values are returned at the route's frequency. ``period`` strings ``YYYY``, ``YYYY-MM`` and
``YYYY-MM-DD`` map to ``as_of`` dates. Rows outside the requested range are dropped. EIA
publishes no vintages, so a non-``None`` vintage raises ``ProviderError(NOT_FOUND)``.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Final

import httpx

from platform_data.archive import RawArchive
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
from platform_data.retry import call_with_retry

TERMS_CHECKED: Final = date(2026, 12, 7)
TERMS_URLS: Final = (
    "https://www.eia.gov/opendata/",
    "https://www.eia.gov/opendata/documentation.php",
    "https://www.eia.gov/about/copyrights_reuse.php",
)
BASE_URL: Final = "https://api.eia.gov/v2"
PROVIDER_ID: Final = "eia"
API_KEY_ENV: Final = "EIA_API_KEY"
RATE_LIMIT: Final = RateLimit(per_second=1.0)
PAGE_LENGTH: Final = 5000
USER_AGENT: Final = "platform-data/0.0 (personal research)"

_ROUTE = re.compile(r"^[a-z0-9-]+(?:/[a-z0-9-]+)*$")
_SERIES = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
_TIMEOUT: Final = httpx.Timeout(30.0)


def api_key_from_env() -> str | None:
    """The EIA key from the environment, or ``None``. Never logged or stored."""
    value = os.environ.get(API_KEY_ENV, "").strip()
    return value or None


def _error(kind: ErrorKind, message: str) -> ProviderError:
    return ProviderError(PROVIDER_ID, kind, message)


def split_native(series_id: str) -> tuple[str, str]:
    """Split ``route/SERIES`` at the last slash. Raises ``NOT_FOUND`` on a bad form."""
    route, sep, series = series_id.rpartition("/")
    if not sep or not _ROUTE.fullmatch(route) or not _SERIES.fullmatch(series):
        raise _error(ErrorKind.NOT_FOUND, f"invalid EIA series {series_id!r}")
    return route, series


def _period_to_date(period: object) -> date:
    text = str(period)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return date.fromisoformat(text)
    if re.fullmatch(r"\d{4}-\d{2}", text):
        return date(int(text[:4]), int(text[5:7]), 1)
    if re.fullmatch(r"\d{4}", text):
        return date(int(text), 1, 1)
    raise _error(ErrorKind.BAD_DATA, f"unsupported period {text!r}")


class EiaProvider:
    """EIA v2 adapter. ``transport``, ``clock``, ``sleep`` and ``api_key`` are injectable.
    Without a key, every request returns ``TERMS`` and no HTTP call is made."""

    id: str = PROVIDER_ID
    terms_checked: date = TERMS_CHECKED
    rate_limit: RateLimit = RATE_LIMIT

    def __init__(
        self,
        *,
        api_key: str | None = None,
        transport: httpx.BaseTransport | None = None,
        archive: RawArchive | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        self._key = api_key
        self._client = httpx.Client(
            transport=transport,
            timeout=_TIMEOUT,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        )
        self._archive = archive
        self._clock = clock
        self._sleep = sleep
        if sleep is None:
            self._limiter = RateLimiter(RATE_LIMIT)
        else:
            self._limiter = RateLimiter(RATE_LIMIT, sleep=sleep)

    # ----- Provider protocol -------------------------------------------------

    def fetch(self, request: Request) -> Result[Payload, ProviderError]:
        """Keys: ``op`` (only ``observations``), ``series``, ``start`` and ``end``
        (ISO dates). Never raises for provider failures."""
        try:
            return self._fetch(request)
        except ProviderError as exc:
            return Err(exc)
        except Exception as exc:  # convert anything unexpected at the boundary
            return Err(_error(ErrorKind.BAD_DATA, f"unexpected: {type(exc).__name__}"))

    def _fetch(self, request: Request) -> Result[Payload, ProviderError]:
        if request.get("op") != "observations":
            return Err(_error(ErrorKind.BAD_DATA, f"unknown op {request.get('op')!r}"))
        route, series = split_native(request.get("series", ""))
        if not self._key:
            return Err(_error(ErrorKind.TERMS, f"{API_KEY_ENV} is not configured"))
        try:
            start = date.fromisoformat(request["start"])
            end = date.fromisoformat(request["end"])
        except (KeyError, ValueError):
            return Err(_error(ErrorKind.BAD_DATA, "start and end must be ISO dates"))
        if start > end:
            return Err(_error(ErrorKind.BAD_DATA, "start is after end"))
        return self._observations(route, series, start, end)

    # ----- HTTP --------------------------------------------------------------

    def _get_page(
        self, route: str, series: str, start: date, end: date, offset: int
    ) -> tuple[bytes, dict[str, Any]]:
        self._limiter.acquire()
        # Period bounds at month granularity keep monthly rows that EIA would otherwise
        # skip. Rows are filtered to the exact range after parsing.
        params = {
            "api_key": self._key or "",
            "data[]": "value",
            "facets[series][]": series,
            "start": f"{start:%Y-%m}",
            "end": f"{end:%Y-%m}",
            "offset": str(offset),
            "length": str(PAGE_LENGTH),
        }
        try:
            response = self._client.get(f"{BASE_URL}/{route}/data/", params=params)
        except httpx.TimeoutException as exc:
            raise _error(
                ErrorKind.UNAVAILABLE, f"timeout: {type(exc).__name__}"
            ) from exc
        except httpx.TransportError as exc:
            raise _error(
                ErrorKind.UNAVAILABLE, f"network: {type(exc).__name__}"
            ) from exc

        status = response.status_code
        if status == 429:
            raise _error(ErrorKind.RATE_LIMITED, "HTTP 429")
        if status >= 500:
            raise _error(ErrorKind.UNAVAILABLE, f"HTTP {status}")
        if status in (401, 403):
            raise _error(
                ErrorKind.TERMS, f"HTTP {status}: key rejected or access disabled"
            )
        if status == 404:
            raise _error(ErrorKind.NOT_FOUND, f"route {route!r} not found")
        if status != 200:
            raise _error(ErrorKind.BAD_DATA, f"HTTP {status}")
        body = response.content
        try:
            data = json.loads(body)
        except ValueError as exc:
            raise _error(ErrorKind.BAD_DATA, f"invalid JSON: {exc}") from exc
        if not isinstance(data, dict) or not isinstance(data.get("response"), dict):
            raise _error(ErrorKind.BAD_DATA, "response object missing")
        return body, data["response"]

    def _raw_ref(self, body: bytes) -> str | None:
        if self._archive is None:
            return None
        return self._archive.store(PROVIDER_ID, body).relative_path

    # ----- operations --------------------------------------------------------

    def _observations(
        self, route: str, series: str, start: date, end: date
    ) -> Result[Payload, ProviderError]:
        try:
            bodies: list[bytes] = []
            rows: list[dict[str, Any]] = []
            offset = 0
            while True:
                body, payload = self._get_page(route, series, start, end, offset)
                bodies.append(body)
                page_rows = payload.get("data")
                if not isinstance(page_rows, list):
                    raise _error(ErrorKind.BAD_DATA, "data is not a list")
                rows.extend(r for r in page_rows if isinstance(r, dict))
                total = int(payload.get("total", len(page_rows)))
                offset += len(page_rows)
                if not page_rows or offset >= total:
                    break
            retrieved = self._clock()
            values: list[Observation] = []
            for row in rows:
                as_of = _period_to_date(row.get("period", ""))
                if not (start <= as_of <= end):
                    continue
                values.append(
                    _observation(
                        f"{route}/{series}", as_of, row.get("value"), retrieved
                    )
                )
        except ProviderError as exc:
            return Err(exc)
        except (TypeError, ValueError) as exc:
            return Err(_error(ErrorKind.BAD_DATA, f"malformed response: {exc}"))
        if not values:
            return Err(_error(ErrorKind.NOT_FOUND, "no rows for series in range"))
        values.sort(key=lambda o: o.as_of)
        return Ok(
            Payload(values=tuple(values), raw_ref=self._raw_ref(b"\n".join(bodies)))
        )

    # ----- domain SeriesSource (economics layer) ----------------------------

    def meta(self, series_id: str) -> Result[Sequence[Observation], ProviderError]:
        """Validates the id and checks that the series has rows in the last year."""
        try:
            split_native(series_id)
        except ProviderError as exc:
            return Err(exc)
        today = self._clock().date()
        return values_of(
            self._retry(
                {
                    "op": "observations",
                    "series": series_id,
                    "start": date(today.year - 1, today.month, 1).isoformat(),
                    "end": today.isoformat(),
                }
            )
        )

    def _retry(self, request: Request) -> Result[Payload, ProviderError]:
        if self._sleep is None:
            return call_with_retry(lambda: self.fetch(request))
        return call_with_retry(lambda: self.fetch(request), sleep=self._sleep)

    def observations(
        self, series_id: str, start: date, end: date, vintage: date | None = None
    ) -> Result[Sequence[Observation], ProviderError]:
        if vintage is not None:
            return Err(_error(ErrorKind.NOT_FOUND, "EIA publishes no vintages"))
        return values_of(
            self._retry(
                {
                    "op": "observations",
                    "series": series_id,
                    "start": start.isoformat(),
                    "end": end.isoformat(),
                }
            )
        )


def _observation(
    series: str, as_of: date, raw: object, retrieved: datetime
) -> Observation:
    if raw is None or str(raw).strip() == "":
        return Observation(
            source=PROVIDER_ID,
            series=series,
            as_of=as_of,
            value=None,
            retrieved_at=retrieved,
            flags=frozenset({"no_value"}),
        )
    try:
        value = Decimal(str(raw))
    except InvalidOperation as exc:
        raise _error(ErrorKind.BAD_DATA, f"non-numeric value {raw!r}") from exc
    return Observation(
        source=PROVIDER_ID,
        series=series,
        as_of=as_of,
        value=value,
        retrieved_at=retrieved,
    )
