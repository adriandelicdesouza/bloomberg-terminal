"""BEA Data API adapter (spec 05 economics layer, #80).

Implements :class:`platform_data.interfaces.SeriesSource` and the
:class:`platform_data.provider.Provider` protocol for the BEA REST API.

Terms checked 2026-12-07 (``TERMS_CHECKED``), from the BEA API terms of service
(https://apps.bea.gov/API/_pdf/bea_api_tos.pdf), read through a summarising fetch:

- Permitted use: the API may be used to build a service that gets BEA data.
- Attribution: a service using the API must show the BEA notice prominently, stating it
  is not endorsed or certified by BEA. ``ATTRIBUTION_NOTICE`` carries the text to show.
- No modification or false representation of content, and no use of the BEA name to
  imply endorsement.
- BEA may limit access or calls (Right to Limit). The user guide states 100 requests and
  100 MB per minute, and 30 errors per minute. This adapter uses 1 request per second.
- The user guide discourages automated retrieval of data that has not been updated. The
  adapter fetches only the explicit ranges requested.

Requests need a registered 36-character UserID, passed in the environment, never in the
code or repo (``BEA_USER_ID``).

NOT LIVE-VERIFIED. The build sandbox's egress policy blocks apps.bea.gov, so the
response shape follows the BEA user guide (``BEAAPI.Results.Data`` rows with
``DataValue`` strings that may contain commas). Run the live test
(``PLATFORM_LIVE_TESTS=1``) from a machine that can reach BEA before relying on it.

BEA does not publish vintages here, so ``vintage`` requests are rejected.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable, Mapping, Sequence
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
    "https://apps.bea.gov/API/_pdf/bea_api_tos.pdf",
    "https://apps.bea.gov/api/_pdf/bea_web_service_api_user_guide.pdf",
)
ATTRIBUTION_NOTICE: Final = (
    "This service uses the BEA Data API but is not endorsed or certified by BEA."
)
BASE_URL: Final = "https://apps.bea.gov/api/data"
PROVIDER_ID: Final = "bea"
RATE_LIMIT: Final = RateLimit(per_second=1.0)
USER_AGENT: Final = "platform-data/0.0 (personal research)"

_TIMEOUT: Final = httpx.Timeout(20.0)
_PERIOD = re.compile(r"^(\d{4})(?:Q([1-4])|M(\d{2}))?$")
_SERIES = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")


def _error(kind: ErrorKind, message: str) -> ProviderError:
    return ProviderError(PROVIDER_ID, kind, message)


def _period_start(text: str) -> date:
    """First day of a BEA period: ``2024`` (year), ``2024Q1`` (quarter), ``2024M01``."""
    match = _PERIOD.fullmatch(text)
    if match is None:
        raise _error(ErrorKind.BAD_DATA, f"unexpected TimePeriod {text!r}")
    year = int(match.group(1))
    if match.group(2):
        month = (int(match.group(2)) - 1) * 3 + 1
    elif match.group(3):
        month = int(match.group(3))
    else:
        month = 1
    try:
        return date(year, month, 1)
    except ValueError as exc:
        raise _error(ErrorKind.BAD_DATA, f"invalid TimePeriod {text!r}") from exc


class BeaProvider:
    """BEA adapter. ``transport``, ``clock``, ``sleep`` and ``user_id`` are
    injectable."""

    id: str = PROVIDER_ID
    terms_checked: date = TERMS_CHECKED
    rate_limit: RateLimit = RATE_LIMIT

    def __init__(
        self,
        *,
        user_id: str | None = None,
        transport: httpx.BaseTransport | None = None,
        archive: RawArchive | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        self._user_id = (
            user_id if user_id is not None else os.environ.get("BEA_USER_ID")
        )
        self._client = httpx.Client(
            transport=transport,
            timeout=_TIMEOUT,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        )
        self._archive = archive
        self._clock = clock
        if sleep is None:
            self._limiter = RateLimiter(RATE_LIMIT)
        else:
            self._limiter = RateLimiter(RATE_LIMIT, sleep=sleep)

    # ----- Provider protocol -------------------------------------------------

    def fetch(self, request: Request) -> Result[Payload, ProviderError]:
        """Run one request. Keys: ``op`` (``observations``), ``series`` (a dataset key
        as ``DATASET/TableName/LineNumber/Frequency``, e.g. ``NIPA/T10101/1/Q``),
        and ``start`` and ``end`` (ISO dates). Never raises for provider failures."""
        try:
            return self._fetch(request)
        except ProviderError as exc:
            return Err(exc)
        except Exception as exc:  # convert anything unexpected at the boundary
            return Err(_error(ErrorKind.BAD_DATA, f"unexpected: {exc!r}"))

    def _fetch(self, request: Request) -> Result[Payload, ProviderError]:
        if request.get("op", "") != "observations":
            return Err(_error(ErrorKind.BAD_DATA, "only the observations op is built"))
        if not self._user_id:
            return Err(_error(ErrorKind.TERMS, "BEA_USER_ID is not set"))
        series = request.get("series", "")
        parts = series.split("/")
        if len(parts) != 4 or not all(_SERIES.fullmatch(p) for p in parts):
            return Err(_error(ErrorKind.NOT_FOUND, f"invalid series key {series!r}"))
        try:
            start = date.fromisoformat(request["start"])
            end = date.fromisoformat(request["end"])
        except (KeyError, ValueError):
            return Err(_error(ErrorKind.BAD_DATA, "start and end must be ISO dates"))
        if start > end:
            return Err(_error(ErrorKind.BAD_DATA, "start is after end"))
        return self._observations(parts, series, start, end)

    # ----- HTTP --------------------------------------------------------------

    def _get_json(self, params: Mapping[str, str]) -> tuple[bytes, dict[str, Any]]:
        self._limiter.acquire()
        try:
            response = self._client.get(BASE_URL, params=params)
        except httpx.TimeoutException as exc:
            raise _error(ErrorKind.UNAVAILABLE, f"timeout: {exc}") from exc
        except httpx.TransportError as exc:
            raise _error(ErrorKind.UNAVAILABLE, f"network: {exc}") from exc

        status = response.status_code
        if status == 429:
            raise _error(ErrorKind.RATE_LIMITED, "HTTP 429")
        if status >= 500:
            raise _error(ErrorKind.UNAVAILABLE, f"HTTP {status}")
        if status in (401, 403):
            raise _error(ErrorKind.TERMS, f"HTTP {status}")
        if status != 200:
            raise _error(ErrorKind.BAD_DATA, f"HTTP {status}")

        body = response.content
        try:
            data = json.loads(body)
        except ValueError as exc:
            raise _error(ErrorKind.BAD_DATA, f"invalid JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise _error(ErrorKind.BAD_DATA, "top-level JSON is not an object")
        return body, data

    def _raw_ref(self, body: bytes) -> str | None:
        if self._archive is None:
            return None
        return self._archive.store(PROVIDER_ID, body).relative_path

    # ----- operations --------------------------------------------------------

    def _observations(
        self, parts: list[str], series: str, start: date, end: date
    ) -> Result[Payload, ProviderError]:
        dataset, table, line, frequency = parts
        try:
            body, data = self._get_json(
                {
                    "UserID": self._user_id or "",
                    "method": "GetData",
                    "datasetname": dataset,
                    "TableName": table,
                    "LineNumber": line,
                    "Frequency": frequency,
                    "Year": ",".join(str(y) for y in range(start.year, end.year + 1)),
                    "ResultFormat": "JSON",
                }
            )
            rows = _data_rows(data)
            retrieved = self._clock()
            values = tuple(
                _observation(series, row, retrieved)
                for row in rows
                if _period_start_or_none(row) is not None
                and start <= _period_start(row["TimePeriod"]) <= end
            )
        except ProviderError as exc:
            return Err(exc)
        return Ok(Payload(values=values, raw_ref=self._raw_ref(body)))

    # ----- domain SeriesSource (economics layer) ----------------------------

    def meta(self, series_id: str) -> Result[Sequence[Observation], ProviderError]:
        return Err(_error(ErrorKind.NOT_FOUND, "BEA metadata is not built"))

    def observations(
        self, series_id: str, start: date, end: date, vintage: date | None = None
    ) -> Result[Sequence[Observation], ProviderError]:
        if vintage is not None:
            return Err(
                _error(ErrorKind.NOT_FOUND, "BEA does not publish vintages here")
            )
        request: Request = {
            "op": "observations",
            "series": series_id,
            "start": start.isoformat(),
            "end": end.isoformat(),
        }
        return values_of(call_with_retry(lambda: self.fetch(request)))


def _data_rows(data: dict[str, Any]) -> list[dict[str, Any]]:
    """BEA wraps answers as ``{"BEAAPI": {"Results": {"Data": [...]}}}``; errors sit in
    ``Results.Error``."""
    results = data.get("BEAAPI", {}).get("Results")
    if not isinstance(results, dict):
        raise _error(ErrorKind.BAD_DATA, "BEAAPI.Results missing")
    if "Error" in results:
        message = results["Error"].get("APIErrorDescription", "BEA error")
        raise _error(ErrorKind.BAD_DATA, str(message))
    rows = results.get("Data")
    if not isinstance(rows, list):
        raise _error(ErrorKind.BAD_DATA, "Results.Data missing")
    return rows


def _period_start_or_none(row: dict[str, Any]) -> date | None:
    if not isinstance(row.get("TimePeriod"), str):
        return None
    return _period_start(row["TimePeriod"])


def _observation(series: str, row: dict[str, Any], retrieved: datetime) -> Observation:
    as_of = _period_start(row["TimePeriod"])
    raw = row.get("DataValue")
    if raw is None or raw in ("", "(NA)", "(D)", "(NM)"):
        # BEA suppresses or does not measure this cell. Kept as None, never filled.
        return Observation(
            source=PROVIDER_ID,
            series=series,
            as_of=as_of,
            value=None,
            retrieved_at=retrieved,
            flags=frozenset({"no_value"}),
        )
    try:
        value = Decimal(str(raw).replace(",", ""))
    except InvalidOperation as exc:
        raise _error(ErrorKind.BAD_DATA, f"non-numeric value {raw!r}") from exc
    return Observation(
        source=PROVIDER_ID,
        series=series,
        as_of=as_of,
        value=value,
        retrieved_at=retrieved,
    )
