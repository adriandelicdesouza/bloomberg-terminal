"""Statistics Canada Web Data Service adapter (spec 05 economics layer, #81).

Implements :class:`platform_data.interfaces.SeriesSource` and the
:class:`platform_data.provider.Provider` protocol for the WDS REST API.

Terms checked 2026-12-07 (``TERMS_CHECKED``):

- Licence: Statistics Canada Open Licence, https://statcan.gc.ca/reference/licence .
  Attribution is required when the data is redistributed.
- WDS limits (user guide, Availability): 50 requests/second server-wide and 25
  requests/second per IP. This adapter uses 5 requests/second, well inside that.
- Base URL: https://www150.statcan.gc.ca/t1/wds/rest/ .
- Endpoints used: ``getDataFromVectorByReferencePeriodRange`` (GET, observations) and
  ``getSeriesInfoFromVector`` (POST, metadata).

NOT LIVE-VERIFIED. The build sandbox's egress policy blocks www150.statcan.gc.ca, so the
response shape here follows the WDS user guide. Run the live test
(``PLATFORM_LIVE_TESTS=1``) from a machine that can reach StatCan before relying on it.

WDS has no revisions for this use, so ``vintage`` is always ``None``. A non-``None``
vintage request is rejected. Reference periods come as ``YYYY``, ``YYYY-MM`` or
``YYYY-MM-DD``. A year or month maps to its first day, and a full date is kept as
given. A missing or null
value is kept as ``None`` with the ``no_value`` flag, never filled.
"""

from __future__ import annotations

import json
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
    "https://statcan.gc.ca/reference/licence",
    "https://statcan.gc.ca/eng/developers/wds",
)
BASE_URL: Final = "https://www150.statcan.gc.ca/t1/wds/rest"
PROVIDER_ID: Final = "statcan_wds"
RATE_LIMIT: Final = RateLimit(per_second=5.0)
USER_AGENT: Final = "platform-data/0.0 (personal research)"

_VECTOR = re.compile(r"^[0-9]{1,12}$")
_REF_PERIOD = re.compile(r"^(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?$")
_TIMEOUT: Final = httpx.Timeout(20.0)


def _error(kind: ErrorKind, message: str) -> ProviderError:
    return ProviderError(PROVIDER_ID, kind, message)


def _ref_period_start(text: str) -> date:
    """First day of a WDS reference period (``YYYY``, ``YYYY-MM`` or ``YYYY-MM-DD``)."""
    match = _REF_PERIOD.fullmatch(text)
    if match is None:
        raise _error(ErrorKind.BAD_DATA, f"unexpected refPer {text!r}")
    year = int(match.group(1))
    month = int(match.group(2) or 1)
    day = int(match.group(3) or 1)
    try:
        return date(year, month, day)
    except ValueError as exc:
        raise _error(ErrorKind.BAD_DATA, f"invalid refPer {text!r}") from exc


class StatCanProvider:
    """WDS adapter. ``transport``, ``clock`` and ``sleep`` are injectable."""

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
        if sleep is None:
            self._limiter = RateLimiter(RATE_LIMIT)
        else:
            self._limiter = RateLimiter(RATE_LIMIT, sleep=sleep)

    # ----- Provider protocol -------------------------------------------------

    def fetch(self, request: Request) -> Result[Payload, ProviderError]:
        """Run one request. Keys: ``op`` (``observations`` or ``meta``), ``series`` (a
        vector id), and for observations ``start`` and ``end`` (ISO dates). Never raises
        for provider failures."""
        try:
            return self._fetch(request)
        except ProviderError as exc:
            return Err(exc)
        except Exception as exc:  # convert anything unexpected at the boundary
            return Err(_error(ErrorKind.BAD_DATA, f"unexpected: {exc!r}"))

    def _fetch(self, request: Request) -> Result[Payload, ProviderError]:
        op = request.get("op", "")
        vector = request.get("series", "")
        if not _VECTOR.fullmatch(vector):
            return Err(_error(ErrorKind.NOT_FOUND, f"invalid vector id {vector!r}"))
        if op == "meta":
            return self._meta(vector)
        if op == "observations":
            try:
                start = date.fromisoformat(request["start"])
                end = date.fromisoformat(request["end"])
            except (KeyError, ValueError):
                return Err(
                    _error(ErrorKind.BAD_DATA, "start and end must be ISO dates")
                )
            return self._observations(vector, start, end)
        return Err(_error(ErrorKind.BAD_DATA, f"unknown op {op!r}"))

    # ----- HTTP --------------------------------------------------------------

    def _request_json(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, str] | None = None,
        body: Any = None,
    ) -> tuple[bytes, Any]:
        self._limiter.acquire()
        try:
            if method == "GET":
                response = self._client.get(f"{BASE_URL}{path}", params=params)
            else:
                response = self._client.post(f"{BASE_URL}{path}", json=body)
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

        body_bytes = response.content
        try:
            data = json.loads(body_bytes)
        except ValueError as exc:
            raise _error(ErrorKind.BAD_DATA, f"invalid JSON: {exc}") from exc
        return body_bytes, data

    def _raw_ref(self, body: bytes) -> str | None:
        if self._archive is None:
            return None
        return self._archive.store(PROVIDER_ID, body).relative_path

    # ----- operations --------------------------------------------------------

    def _meta(self, vector: str) -> Result[Payload, ProviderError]:
        try:
            body, data = self._request_json(
                "POST", "/getSeriesInfoFromVector", body=[{"vectorId": int(vector)}]
            )
        except ProviderError as exc:
            return Err(exc)
        obj = _single_object(data)
        if obj is None:
            return Err(_error(ErrorKind.BAD_DATA, "object missing from metadata"))
        meta = {
            "title_en": str(obj.get("SeriesTitleEn", "")),
            "frequency_code": str(obj.get("frequencyCode", "")),
            "scalar_factor_code": str(obj.get("scalarFactorCode", "")),
            "unit": str(obj.get("memberUomCode", "")),
        }
        retrieved = self._clock()
        obs = Observation(
            source=PROVIDER_ID,
            series=vector,
            as_of=retrieved.date(),
            value=None,
            retrieved_at=retrieved,
            flags=frozenset({"meta_only"}),
        )
        return Ok(Payload(values=(obs,), raw_ref=self._raw_ref(body), meta=meta))

    def _observations(
        self, vector: str, start: date, end: date
    ) -> Result[Payload, ProviderError]:
        if start > end:
            return Err(_error(ErrorKind.BAD_DATA, "start is after end"))
        try:
            body, data = self._request_json(
                "GET",
                "/getDataFromVectorByReferencePeriodRange",
                params={
                    "vectorIds": vector,
                    "startRefPeriod": start.isoformat(),
                    "endReferencePeriod": end.isoformat(),
                },
            )
            points = _data_points(data)
            retrieved = self._clock()
            values = tuple(_observation(vector, point, retrieved) for point in points)
        except ProviderError as exc:
            return Err(exc)
        return Ok(Payload(values=values, raw_ref=self._raw_ref(body)))

    # ----- domain SeriesSource (economics layer) ----------------------------

    def meta(self, series_id: str) -> Result[Sequence[Observation], ProviderError]:
        result = call_with_retry(
            lambda: self.fetch({"op": "meta", "series": series_id})
        )
        return values_of(result)

    def observations(
        self, series_id: str, start: date, end: date, vintage: date | None = None
    ) -> Result[Sequence[Observation], ProviderError]:
        if vintage is not None:
            return Err(
                _error(ErrorKind.NOT_FOUND, "WDS does not publish vintages here")
            )
        request: Request = {
            "op": "observations",
            "series": series_id,
            "start": start.isoformat(),
            "end": end.isoformat(),
        }
        return values_of(call_with_retry(lambda: self.fetch(request)))


def _single_object(data: Any) -> dict[str, Any] | None:
    """WDS wraps each answer as ``[{"status": ..., "object": {...}}]``."""
    if not isinstance(data, list) or len(data) != 1 or not isinstance(data[0], dict):
        return None
    if data[0].get("status") != "SUCCESS":
        raise _error(ErrorKind.BAD_DATA, f"WDS status {data[0].get('status')!r}")
    obj = data[0].get("object")
    return obj if isinstance(obj, dict) else None


def _data_points(data: Any) -> list[dict[str, Any]]:
    obj = _single_object(data)
    if obj is None:
        raise _error(ErrorKind.BAD_DATA, "object missing from data response")
    points = obj.get("vectorDataPoint")
    if not isinstance(points, list):
        raise _error(ErrorKind.BAD_DATA, "vectorDataPoint missing")
    for point in points:
        if not isinstance(point, dict) or not isinstance(point.get("refPer"), str):
            raise _error(ErrorKind.BAD_DATA, "data point without refPer")
    return points


def _observation(
    vector: str, point: dict[str, Any], retrieved: datetime
) -> Observation:
    as_of = _ref_period_start(point["refPer"])
    raw = point.get("value")
    if raw is None or raw == "":
        # The source reported no value for this period. Kept as None, never filled.
        return Observation(
            source=PROVIDER_ID,
            series=vector,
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
        series=vector,
        as_of=as_of,
        value=value,
        retrieved_at=retrieved,
    )
