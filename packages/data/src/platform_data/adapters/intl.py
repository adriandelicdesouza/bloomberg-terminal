# ruff: noqa: E501  (long source URLs in the terms docstring)
"""World Bank Indicators adapter (spec 05 economics layer, D7 / D7a / D7c, issue #81).

Implements :class:`platform_data.interfaces.SeriesSource` for the World Bank v2 API.
StatCan, ECB and IMF are not implemented here. See the issue #81 comment for the reasons.

Terms and endpoints checked 2026-12-07 (``TERMS_CHECKED``):

- Terms: the World Bank website terms, linked from
  https://datahelpdesk.worldbank.org/knowledgebase/articles/889392-about-the-indicators-api-documentation.
  The page says continued use of the website means acceptance of those terms. It names
  no API key requirement and no request limit. The CC BY 4.0 licence and attribution
  requirement were not confirmed on the fetched page; confirm before redistribution.
- Endpoint: ``GET https://api.worldbank.org/v2/country/{iso3}/indicator/{code}`` with
  ``format=json``, ``date=START:END``, ``per_page`` and ``page``. The v2 path is confirmed
  on the API documentation page.
- Invalid indicator or country codes are reported as a ``message`` list, handled as
  ``not_found``.

Rate limit used: two requests per second, client-side. The source publishes no number, so
this is our conservative choice. Retry and back-off are delegated to
:func:`platform_data.retry.call_with_retry`.

Series ids are ``WB:{ISO3}.{INDICATOR}``, for example ``WB:CAN.NY.GDP.MKTP.CD``. The
country is the part before the first dot. Values are annual; each ``as_of`` is 1 January
of the reported year. Vintages are not published, so a non-``None`` vintage raises
``ProviderError(NOT_FOUND)``.
"""

from __future__ import annotations

import json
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
    "https://datahelpdesk.worldbank.org/knowledgebase/articles/889392-about-the-indicators-api-documentation",
    "https://datahelpdesk.worldbank.org/knowledgebase/articles/898581-api-basic-call-structures",
)
BASE_URL: Final = "https://api.worldbank.org/v2"
PROVIDER_ID: Final = "world_bank"
RATE_LIMIT: Final = RateLimit(per_second=2.0)
PER_PAGE: Final = 1000
USER_AGENT: Final = "platform-data/0.0 (personal research)"

_SERIES = re.compile(r"^([A-Za-z]{3})\.([A-Za-z0-9._]+)$")
_YEAR = re.compile(r"^\d{4}$")
_TIMEOUT: Final = httpx.Timeout(20.0)


def _error(kind: ErrorKind, message: str) -> ProviderError:
    return ProviderError(PROVIDER_ID, kind, message)


def split_native(series_id: str) -> tuple[str, str]:
    """Split ``ISO3.INDICATOR``. Raises ``ProviderError(NOT_FOUND)`` on a bad form."""
    match = _SERIES.fullmatch(series_id)
    if match is None:
        raise _error(ErrorKind.NOT_FOUND, f"invalid World Bank series {series_id!r}")
    return match.group(1).upper(), match.group(2)


class WorldBankProvider:
    """World Bank adapter. ``transport``, ``clock`` and ``sleep`` are injectable."""

    id: str = PROVIDER_ID
    terms_checked: date = TERMS_CHECKED
    rate_limit: RateLimit = RATE_LIMIT

    def __init__(
        self,
        *,
        transport: httpx.BaseTransport | None = None,
        archive: RawArchive | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], None] | None = None,
    ) -> None:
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
            return Err(_error(ErrorKind.BAD_DATA, f"unexpected: {exc!r}"))

    def _fetch(self, request: Request) -> Result[Payload, ProviderError]:
        if request.get("op") != "observations":
            return Err(_error(ErrorKind.BAD_DATA, f"unknown op {request.get('op')!r}"))
        country, indicator = split_native(request.get("series", ""))
        try:
            start = date.fromisoformat(request["start"])
            end = date.fromisoformat(request["end"])
        except (KeyError, ValueError):
            return Err(_error(ErrorKind.BAD_DATA, "start and end must be ISO dates"))
        if start > end:
            return Err(_error(ErrorKind.BAD_DATA, "start is after end"))
        return self._observations(country, indicator, start, end)

    # ----- HTTP --------------------------------------------------------------

    def _get_page(
        self, country: str, indicator: str, start: date, end: date, page: int
    ) -> tuple[bytes, list[Any]]:
        self._limiter.acquire()
        params = {
            "format": "json",
            "date": f"{start.year}:{end.year}",
            "per_page": str(PER_PAGE),
            "page": str(page),
        }
        url = f"{BASE_URL}/country/{country}/indicator/{indicator}"
        try:
            response = self._client.get(url, params=params)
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
        if status != 200:
            raise _error(ErrorKind.BAD_DATA, f"HTTP {status}")
        body = response.content
        try:
            # parse_float=str keeps the source's decimal text exact (no float rounding).
            data = json.loads(body, parse_float=str)
        except ValueError as exc:
            raise _error(ErrorKind.BAD_DATA, f"invalid JSON: {exc}") from exc
        if not isinstance(data, list) or not data or not isinstance(data[0], dict):
            raise _error(ErrorKind.BAD_DATA, "response is not a [meta, data] array")
        if "message" in data[0]:
            raise _error(
                ErrorKind.NOT_FOUND, f"World Bank rejected {country}.{indicator}"
            )
        if len(data) != 2:
            raise _error(ErrorKind.BAD_DATA, "response array has wrong length")
        rows = data[1]
        if rows is None:
            raise _error(ErrorKind.NOT_FOUND, f"no data for {country}.{indicator}")
        if not isinstance(rows, list):
            raise _error(ErrorKind.BAD_DATA, "data is not a list")
        return body, [data[0], rows]

    def _raw_ref(self, body: bytes) -> str | None:
        if self._archive is None:
            return None
        return self._archive.store(PROVIDER_ID, body).relative_path

    # ----- operations --------------------------------------------------------

    def _observations(
        self, country: str, indicator: str, start: date, end: date
    ) -> Result[Payload, ProviderError]:
        try:
            bodies: list[bytes] = []
            rows: list[dict[str, Any]] = []
            page = 1
            while True:
                body, (meta, page_rows) = self._get_page(
                    country, indicator, start, end, page
                )
                bodies.append(body)
                rows.extend(page_rows)
                pages = int(meta.get("pages", 1))
                if page >= pages:
                    break
                page += 1
            retrieved = self._clock()
            values = [
                _observation(f"{country}.{indicator}", row, retrieved, start, end)
                for row in rows
                if isinstance(row, dict)
            ]
        except ProviderError as exc:
            return Err(exc)
        except (TypeError, ValueError) as exc:
            return Err(_error(ErrorKind.BAD_DATA, f"malformed metadata: {exc}"))
        if not values:
            return Err(_error(ErrorKind.NOT_FOUND, "no observations in range"))
        values.sort(key=lambda o: o.as_of)
        return Ok(
            Payload(
                values=tuple(values),
                raw_ref=self._raw_ref(b"\n".join(bodies)),
                meta={"country": country, "indicator": indicator},
            )
        )

    # ----- domain SeriesSource (economics layer) ----------------------------

    def meta(self, series_id: str) -> Result[Sequence[Observation], ProviderError]:
        """Metadata is not returned by the data endpoint. Validates the id and returns a
        value-less ``meta_only`` marker so callers can see the series was checked."""
        try:
            country, indicator = split_native(series_id)
        except ProviderError as exc:
            return Err(exc)
        retrieved = self._clock()
        marker = Observation(
            source=PROVIDER_ID,
            series=f"{country}.{indicator}",
            as_of=retrieved.date(),
            value=None,
            retrieved_at=retrieved,
            flags=frozenset({"meta_only"}),
        )
        return Ok((marker,))

    def observations(
        self, series_id: str, start: date, end: date, vintage: date | None = None
    ) -> Result[Sequence[Observation], ProviderError]:
        if vintage is not None:
            return Err(_error(ErrorKind.NOT_FOUND, "World Bank publishes no vintages"))
        request: Request = {
            "op": "observations",
            "series": series_id,
            "start": start.isoformat(),
            "end": end.isoformat(),
        }
        if self._sleep is None:
            result = call_with_retry(lambda: self.fetch(request))
        else:
            result = call_with_retry(lambda: self.fetch(request), sleep=self._sleep)
        return values_of(result)


def _observation(
    series: str, row: dict[str, Any], retrieved: datetime, start: date, end: date
) -> Observation:
    year = row.get("date")
    if not isinstance(year, str) or not _YEAR.fullmatch(year):
        raise _error(ErrorKind.BAD_DATA, f"bad year {year!r}")
    as_of = date(int(year), 1, 1)
    if not (start.year <= int(year) <= end.year):
        raise _error(ErrorKind.BAD_DATA, f"year {year} outside requested range")
    raw = row.get("value")
    if raw is None:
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
