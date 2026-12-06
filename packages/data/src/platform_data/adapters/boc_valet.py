"""Bank of Canada Valet adapter (spec 05 economics layer, D7 / D7a / D7c).

Implements :class:`platform_data.interfaces.SeriesSource` and the
:class:`platform_data.provider.Provider` protocol for the Valet JSON API.

Terms and endpoints verified 2026-12-06 (``TERMS_CHECKED``):

- Terms: https://www.bankofcanada.ca/terms/ . Section 3 prohibits circumventing the
  Bank's limits on the number or frequency of requests, including for retrieving
  financial data. No numeric limit is published, and automated personal research
  access is not prohibited. Attribution is required when the data is redistributed.
- Valet docs: https://www.bankofcanada.ca/valet/docs
- How-to (request limits, caching guidance): https://www.bankofcanada.ca/valet-api-how-to/
- Endpoints used: ``/valet/observations/{series}/json`` (start_date, end_date) and
  ``/valet/series/{series}/json`` (metadata).

Rate limit used: one request per second (client-side, :class:`RateLimit`). Retry and
back-off are delegated to :func:`platform_data.retry.call_with_retry`.

Valet is not revisable, so ``vintage`` is always ``None``. A non-``None`` vintage
request raises ``ProviderError(NOT_FOUND)`` from the domain method. Series metadata is
returned in :attr:`Payload.meta`. The domain ``meta`` method returns a value-less
:class:`Observation` because the shared ``Observation`` type has no metadata field.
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
)
from platform_data.ratelimit import RateLimiter
from platform_data.result import Err, Ok, Result
from platform_data.retry import call_with_retry

TERMS_CHECKED: Final = date(2026, 12, 6)
TERMS_URLS: Final = (
    "https://www.bankofcanada.ca/terms/",
    "https://www.bankofcanada.ca/valet/docs",
    "https://www.bankofcanada.ca/valet-api-how-to/",
)
BASE_URL: Final = "https://www.bankofcanada.ca/valet"
PROVIDER_ID: Final = "boc_valet"
RATE_LIMIT: Final = RateLimit(per_second=1.0)
USER_AGENT: Final = "platform-data/0.0 (personal research)"

_SERIES_NAME = re.compile(r"^[A-Za-z0-9_]{1,64}$")
_TIMEOUT: Final = httpx.Timeout(20.0)


def _error(kind: ErrorKind, message: str) -> ProviderError:
    return ProviderError(PROVIDER_ID, kind, message)


def _message(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return ""
    if isinstance(payload, dict) and isinstance(payload.get("message"), str):
        return payload["message"]
    return ""


def _unwrap_payload(result: Result[Payload, ProviderError]) -> Payload:
    """Domain methods have no Result in their signature, so a failure is raised here,
    at the domain boundary only. The public ``fetch`` never raises."""
    if isinstance(result, Ok):
        return result.value
    raise result.error


class BocValetProvider:
    """Valet adapter. ``transport``, ``clock`` and ``sleep`` are injectable."""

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
        """Run one request. Keys: ``op`` (``observations`` or ``meta``), ``series``,
        and for observations ``start`` and ``end`` (ISO dates). Never raises for
        provider failures."""
        try:
            return self._fetch(request)
        except ProviderError as exc:
            return Err(exc)
        except Exception as exc:  # convert anything unexpected at the boundary
            return Err(_error(ErrorKind.BAD_DATA, f"unexpected: {exc!r}"))

    def _fetch(self, request: Request) -> Result[Payload, ProviderError]:
        op = request.get("op", "")
        series = request.get("series", "")
        if not _SERIES_NAME.fullmatch(series):
            return Err(_error(ErrorKind.NOT_FOUND, f"invalid series id {series!r}"))
        if op == "meta":
            return self._meta(series)
        if op == "observations":
            try:
                start = date.fromisoformat(request["start"])
                end = date.fromisoformat(request["end"])
            except (KeyError, ValueError):
                return Err(
                    _error(ErrorKind.BAD_DATA, "start and end must be ISO dates")
                )
            return self._observations(series, start, end)
        return Err(_error(ErrorKind.BAD_DATA, f"unknown op {op!r}"))

    # ----- HTTP --------------------------------------------------------------

    def _get_json(
        self, path: str, params: Mapping[str, str] | None = None
    ) -> tuple[bytes, dict[str, Any]]:
        self._limiter.acquire()
        try:
            response = self._client.get(f"{BASE_URL}{path}", params=params)
        except httpx.TimeoutException as exc:
            raise _error(ErrorKind.UNAVAILABLE, f"timeout: {exc}") from exc
        except httpx.TransportError as exc:
            raise _error(ErrorKind.UNAVAILABLE, f"network: {exc}") from exc

        status = response.status_code
        if status == 429:
            raise _error(ErrorKind.RATE_LIMITED, "HTTP 429")
        if status >= 500:
            raise _error(ErrorKind.UNAVAILABLE, f"HTTP {status}")
        if status == 404:
            raise _error(ErrorKind.NOT_FOUND, _message(response) or "HTTP 404")
        if status in (401, 403):
            raise _error(ErrorKind.TERMS, f"HTTP {status}")
        if status != 200:
            raise _error(ErrorKind.BAD_DATA, f"HTTP {status}: {_message(response)}")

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

    def _meta(self, series: str) -> Result[Payload, ProviderError]:
        try:
            body, data = self._get_json(f"/series/{series}/json")
        except ProviderError as exc:
            return Err(exc)
        details = data.get("seriesDetails")
        if not isinstance(details, dict) or details.get("name") != series:
            return Err(
                _error(ErrorKind.BAD_DATA, "seriesDetails missing or mismatched")
            )
        info = details.get("metadata")
        info = info if isinstance(info, dict) else {}
        meta = {
            "label": str(details.get("label", "")),
            "frequency": str(info.get("frequency", "")),
            "unit": str(info.get("unit", "")),
        }
        retrieved = self._clock()
        obs = Observation(
            source=PROVIDER_ID,
            series=series,
            as_of=retrieved.date(),
            value=None,
            retrieved_at=retrieved,
            flags=frozenset({"meta_only"}),
        )
        return Ok(Payload(values=(obs,), raw_ref=self._raw_ref(body), meta=meta))

    def _observations(
        self, series: str, start: date, end: date
    ) -> Result[Payload, ProviderError]:
        if start > end:
            return Err(_error(ErrorKind.BAD_DATA, "start is after end"))
        try:
            body, data = self._get_json(
                f"/observations/{series}/json",
                {"start_date": start.isoformat(), "end_date": end.isoformat()},
            )
            rows = _parse_rows(data, series)
            retrieved = self._clock()
            values = tuple(_observation(series, d, raw, retrieved) for d, raw in rows)
        except ProviderError as exc:
            return Err(exc)
        return Ok(Payload(values=values, raw_ref=self._raw_ref(body)))

    # ----- domain SeriesSource (economics layer) ----------------------------

    def meta(self, series_id: str) -> Observation:
        result = call_with_retry(
            lambda: self.fetch({"op": "meta", "series": series_id})
        )
        return _unwrap_payload(result).values[0]

    def observations(
        self, series_id: str, start: date, end: date, vintage: date | None = None
    ) -> Sequence[Observation]:
        if vintage is not None:
            raise _error(ErrorKind.NOT_FOUND, "Valet does not publish vintages")
        request: Request = {
            "op": "observations",
            "series": series_id,
            "start": start.isoformat(),
            "end": end.isoformat(),
        }
        result = call_with_retry(lambda: self.fetch(request))
        return _unwrap_payload(result).values


def _parse_rows(data: dict[str, Any], series: str) -> list[tuple[date, str | None]]:
    rows = data.get("observations")
    if not isinstance(rows, list):
        raise _error(ErrorKind.BAD_DATA, "observations missing")
    parsed: list[tuple[date, str | None]] = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("d"), str):
            raise _error(ErrorKind.BAD_DATA, "row without date")
        try:
            row_date = date.fromisoformat(row["d"])
        except ValueError as exc:
            raise _error(ErrorKind.BAD_DATA, f"bad date {row['d']!r}") from exc
        cell = row.get(series)
        raw = (
            str(cell["v"])
            if isinstance(cell, dict) and cell.get("v") is not None
            else None
        )
        parsed.append((row_date, raw))
    return parsed


def _observation(
    series: str, as_of: date, raw: str | None, retrieved: datetime
) -> Observation:
    if raw is None:
        # The source reported no value for this date. Kept as None, never filled.
        return Observation(
            source=PROVIDER_ID,
            series=series,
            as_of=as_of,
            value=None,
            retrieved_at=retrieved,
            flags=frozenset({"no_value"}),
        )
    try:
        value = Decimal(raw)
    except InvalidOperation as exc:
        raise _error(ErrorKind.BAD_DATA, f"non-numeric value {raw!r}") from exc
    return Observation(
        source=PROVIDER_ID,
        series=series,
        as_of=as_of,
        value=value,
        retrieved_at=retrieved,
    )
