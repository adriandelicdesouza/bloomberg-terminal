# ruff: noqa: E501  (long source URLs in the terms docstring)
"""BLS Public Data API v2 adapter (spec 05 economics layer, D7 / D7a / D7c, issue #80).

Implements :class:`platform_data.interfaces.SeriesSource` for the BLS v2 timeseries API.
BEA is not implemented here; see the issue #80 comment for the terms check.

Terms and endpoints checked 2026-12-07 (``TERMS_CHECKED``):

- BLS API features (https://www.bls.gov/bls/api_features.htm): v2 timeseries API.
  Registration key optional; the page lists v2 limits of 500 queries per day, 50 series
  per query and 20 years per query (v2.0 notes). The page also says the API is open for
  public use. It contains no redistribution or automated-use restriction. The BLS
  copyright and linking page was not read in this check; confirm before redistribution.
- Endpoint: ``POST https://api.bls.gov/publicAPI/v2/timeseries/data/`` with JSON body
  ``seriesid``, ``startyear``, ``endyear`` and optional ``registrationkey``.
- The registration key comes from the caller (environment ``BLS_API_KEY``, read by the
  worker). It is never stored in this module or in tracked files.

Rate limit used: one request per two seconds client-side (our choice, below the
documented daily caps). Retry and back-off are delegated to
:func:`platform_data.retry.call_with_retry`.

Periods: ``Mnn`` (monthly) maps to the first day of the month, ``Qn`` to the first day of
the quarter, ``A01`` to 1 January. ``M13`` (annual average) and ``S01``/``S02`` are skipped,
since they do not describe a single month. Any other period is ``bad_data``.

BLS revises past values, but this adapter does not expose vintages, so a non-``None``
vintage raises ``ProviderError(NOT_FOUND)``, as the BoC Valet adapter does.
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
    "https://www.bls.gov/bls/api_features.htm",
    "https://www.bls.gov/developers/api_signature_v2.htm",
)
ENDPOINT: Final = "https://api.bls.gov/publicAPI/v2/timeseries/data/"
PROVIDER_ID: Final = "bls"
RATE_LIMIT: Final = RateLimit(per_second=0.5)
MAX_YEARS_PER_QUERY: Final = 20
USER_AGENT: Final = "platform-data/0.0 (personal research)"

_SERIES_ID = re.compile(r"^[A-Za-z0-9]{5,30}$")
_TIMEOUT: Final = httpx.Timeout(30.0)
_NO_VALUE_MARKERS: Final = frozenset({"", "-", "(NA)", "(X)"})


def _error(kind: ErrorKind, message: str) -> ProviderError:
    return ProviderError(PROVIDER_ID, kind, message)


def _period_to_date(year: str, period: str) -> date | None:
    """Map a BLS (year, period) pair to a date. ``None`` means skip the row."""
    if not (year.isdigit() and len(year) == 4):
        raise _error(ErrorKind.BAD_DATA, f"bad year {year!r}")
    y = int(year)
    if re.fullmatch(r"M(0[1-9]|1[0-2])", period):
        return date(y, int(period[1:]), 1)
    if re.fullmatch(r"Q0[1-4]", period):
        return date(y, (int(period[2]) - 1) * 3 + 1, 1)
    if period == "A01":
        return date(y, 1, 1)
    if period in {"M13", "S01", "S02"}:
        return None
    raise _error(ErrorKind.BAD_DATA, f"unsupported period {period!r}")


class BlsProvider:
    """BLS v2 adapter. ``transport``, ``clock``, ``sleep`` and ``registration_key`` are
    injectable. Without a key, BLS applies its lower unregistered limits."""

    id: str = PROVIDER_ID
    terms_checked: date = TERMS_CHECKED
    rate_limit: RateLimit = RATE_LIMIT

    def __init__(
        self,
        *,
        registration_key: str | None = None,
        transport: httpx.BaseTransport | None = None,
        archive: RawArchive | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        self._key = registration_key
        self._client = httpx.Client(
            transport=transport,
            timeout=_TIMEOUT,
            headers={"User-Agent": USER_AGENT, "Content-Type": "application/json"},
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
        """Keys: ``op`` (``observations`` or ``meta``), ``series`` and, for observations,
        ``start`` and ``end`` (ISO dates). Never raises for provider failures."""
        try:
            return self._fetch(request)
        except ProviderError as exc:
            return Err(exc)
        except Exception as exc:  # convert anything unexpected at the boundary
            return Err(_error(ErrorKind.BAD_DATA, f"unexpected: {exc!r}"))

    def _fetch(self, request: Request) -> Result[Payload, ProviderError]:
        op = request.get("op", "")
        series = request.get("series", "")
        if not _SERIES_ID.fullmatch(series):
            return Err(_error(ErrorKind.NOT_FOUND, f"invalid series id {series!r}"))
        if op == "meta":
            today = self._clock().date()
            return self._meta(series, today)
        if op == "observations":
            try:
                start = date.fromisoformat(request["start"])
                end = date.fromisoformat(request["end"])
            except (KeyError, ValueError):
                return Err(
                    _error(ErrorKind.BAD_DATA, "start and end must be ISO dates")
                )
            if start > end:
                return Err(_error(ErrorKind.BAD_DATA, "start is after end"))
            return self._observations(series, start, end)
        return Err(_error(ErrorKind.BAD_DATA, f"unknown op {op!r}"))

    # ----- HTTP --------------------------------------------------------------

    def _post(self, series: str, start_year: int, end_year: int) -> tuple[bytes, Any]:
        if end_year - start_year + 1 > MAX_YEARS_PER_QUERY:
            raise _error(
                ErrorKind.BAD_DATA,
                f"range exceeds {MAX_YEARS_PER_QUERY} years per BLS query",
            )
        body: dict[str, Any] = {
            "seriesid": [series],
            "startyear": str(start_year),
            "endyear": str(end_year),
        }
        if self._key:
            body["registrationkey"] = self._key
        self._limiter.acquire()
        try:
            response = self._client.post(ENDPOINT, content=json.dumps(body))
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
        try:
            data = json.loads(response.content)
        except ValueError as exc:
            raise _error(ErrorKind.BAD_DATA, f"invalid JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise _error(ErrorKind.BAD_DATA, "top-level JSON is not an object")

        status_text = data.get("status")
        messages = " ".join(str(m) for m in data.get("message", []) or [])
        if status_text == "REQUEST_NOT_PROCESSED":
            if "threshold" in messages.lower() or "limit" in messages.lower():
                raise _error(ErrorKind.RATE_LIMITED, "BLS daily threshold reached")
            raise _error(ErrorKind.BAD_DATA, "request not processed")
        if status_text != "REQUEST_SUCCEEDED":
            raise _error(ErrorKind.BAD_DATA, f"unexpected status {status_text!r}")
        return response.content, data

    def _raw_ref(self, body: bytes) -> str | None:
        if self._archive is None:
            return None
        return self._archive.store(PROVIDER_ID, body).relative_path

    @staticmethod
    def _series_block(data: dict[str, Any], series: str) -> dict[str, Any]:
        results = data.get("Results")
        blocks = results.get("series") if isinstance(results, dict) else None
        if not isinstance(blocks, list) or not blocks:
            raise _error(ErrorKind.NOT_FOUND, f"series {series} not returned by BLS")
        block = blocks[0]
        if not isinstance(block, dict) or block.get("seriesID") != series:
            raise _error(ErrorKind.BAD_DATA, "seriesID missing or mismatched")
        if not isinstance(block.get("data"), list):
            raise _error(ErrorKind.BAD_DATA, "data missing")
        return block

    # ----- operations --------------------------------------------------------

    def _meta(self, series: str, today: date) -> Result[Payload, ProviderError]:
        try:
            body, data = self._post(series, today.year - 1, today.year)
            block = self._series_block(data, series)
        except ProviderError as exc:
            return Err(exc)
        latest = block["data"][0] if block["data"] else {}
        retrieved = self._clock()
        obs = Observation(
            source=PROVIDER_ID,
            series=series,
            as_of=retrieved.date(),
            value=None,
            retrieved_at=retrieved,
            flags=frozenset({"meta_only"}),
        )
        meta = {
            "series": series,
            "latest_year": str(latest.get("year", "")),
            "latest_period": str(latest.get("period", "")),
            "latest_period_name": str(latest.get("periodName", "")),
        }
        return Ok(Payload(values=(obs,), raw_ref=self._raw_ref(body), meta=meta))

    def _observations(
        self, series: str, start: date, end: date
    ) -> Result[Payload, ProviderError]:
        try:
            body, data = self._post(series, start.year, end.year)
            block = self._series_block(data, series)
            retrieved = self._clock()
            values: list[Observation] = []
            for row in block["data"]:
                if not isinstance(row, dict):
                    raise _error(ErrorKind.BAD_DATA, "data row is not an object")
                as_of = _period_to_date(
                    str(row.get("year", "")), str(row.get("period", ""))
                )
                if as_of is None or not (start <= as_of <= end):
                    continue
                values.append(_observation(series, as_of, row.get("value"), retrieved))
        except ProviderError as exc:
            return Err(exc)
        values.sort(key=lambda o: o.as_of)
        return Ok(Payload(values=tuple(values), raw_ref=self._raw_ref(body)))

    # ----- domain SeriesSource (economics layer) ----------------------------

    def _retry(self, request: Request) -> Result[Payload, ProviderError]:
        if self._sleep is None:
            return call_with_retry(lambda: self.fetch(request))
        return call_with_retry(lambda: self.fetch(request), sleep=self._sleep)

    def meta(self, series_id: str) -> Result[Sequence[Observation], ProviderError]:
        return values_of(self._retry({"op": "meta", "series": series_id}))

    def observations(
        self, series_id: str, start: date, end: date, vintage: date | None = None
    ) -> Result[Sequence[Observation], ProviderError]:
        if vintage is not None:
            return Err(_error(ErrorKind.NOT_FOUND, "BLS adapter exposes no vintages"))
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
    text = "" if raw is None else str(raw).strip()
    if text in _NO_VALUE_MARKERS:
        # BLS marks unavailable values with "-" or "(NA)". Kept as None, never filled.
        return Observation(
            source=PROVIDER_ID,
            series=series,
            as_of=as_of,
            value=None,
            retrieved_at=retrieved,
            flags=frozenset({"no_value"}),
        )
    try:
        value = Decimal(text)
    except InvalidOperation as exc:
        raise _error(ErrorKind.BAD_DATA, f"non-numeric value {text!r}") from exc
    return Observation(
        source=PROVIDER_ID,
        series=series,
        as_of=as_of,
        value=value,
        retrieved_at=retrieved,
    )
