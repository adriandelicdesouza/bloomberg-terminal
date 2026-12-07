"""ECB Data Portal adapter (spec 05 economics layer, #81).

Implements :class:`platform_data.interfaces.SeriesSource` and the
:class:`platform_data.provider.Provider` protocol for the ECB SDMX 2.1 REST API.

Terms checked 2026-12-07 (``TERMS_CHECKED``), from the ECB usage policy
(https://www.ecb.europa.eu/stats/ecb_statistics/governance_and_quality_framework/html/usage_policy.en.html):

- Statistics are provided free of charge, and publicly available ESCB statistics may be
  reused free of charge provided the source is quoted (for example, "Source: ECB
  statistics.").
- The statistics must not be modified. Third-party data is not covered by the free reuse
  right without the originator's permission, so this adapter fetches only ECB series.
- ECB and NCB disclaimers apply. The page names no separate licence.
- Access may be restricted in exceptional cases. The usage policy does not state a rate
  limit, so this adapter uses 1 request per second.
- Attribution to show with the data: ``ATTRIBUTION_NOTICE``.

NOT LIVE-VERIFIED. The build sandbox's egress policy blocks data-api.ecb.europa.eu,
so the response shape follows the SDMX-JSON layout (``dataSets[0].series`` with
``observations``, and periods in ``structure.dimensions.observation[0].values``). Run
the live test (``PLATFORM_LIVE_TESTS=1``) from a machine that can reach the ECB before
relying on it.

The ECB publishes no vintages here, so ``vintage`` requests are rejected.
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
    "https://www.ecb.europa.eu/stats/ecb_statistics/governance_and_quality_framework/html/usage_policy.en.html",
    "https://data.ecb.europa.eu/help/api/overview",
)
ATTRIBUTION_NOTICE: Final = "Source: ECB statistics."
BASE_URL: Final = "https://data-api.ecb.europa.eu/service/data"
PROVIDER_ID: Final = "ecb"
RATE_LIMIT: Final = RateLimit(per_second=1.0)
USER_AGENT: Final = "platform-data/0.0 (personal research)"

_TIMEOUT: Final = httpx.Timeout(20.0)
_SERIES = re.compile(r"^[A-Za-z0-9_+.]{1,128}$")
_PERIOD = re.compile(r"^(\d{4})(?:-(\d{2})|-Q([1-4])|-(\d{2})-(\d{2}))?$")


def _error(kind: ErrorKind, message: str) -> ProviderError:
    return ProviderError(PROVIDER_ID, kind, message)


def _period_start(text: str) -> date:
    """First day of an ECB period: ``2024`` (year), ``2024-03`` (month),
    ``2024-Q1`` (quarter), or ``2024-03-15`` (day)."""
    match = _PERIOD.fullmatch(text)
    if match is None:
        raise _error(ErrorKind.BAD_DATA, f"unexpected period {text!r}")
    year = int(match.group(1))
    if match.group(3):
        month = (int(match.group(3)) - 1) * 3 + 1
        day = 1
    elif match.group(4):
        month, day = int(match.group(4)), int(match.group(5))
    elif match.group(2):
        month, day = int(match.group(2)), 1
    else:
        month, day = 1, 1
    try:
        return date(year, month, day)
    except ValueError as exc:
        raise _error(ErrorKind.BAD_DATA, f"invalid period {text!r}") from exc


class EcbProvider:
    """ECB adapter. ``transport``, ``clock`` and ``sleep`` are injectable."""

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
        """Run one request. Keys: ``op`` (``observations``), ``series`` (``FLOW/KEY``,
        for example ``EXR/D.USD.EUR.SP00.A``), and ``start`` and ``end`` (ISO dates).
        Never raises for provider failures."""
        try:
            return self._fetch(request)
        except ProviderError as exc:
            return Err(exc)
        except Exception as exc:  # convert anything unexpected at the boundary
            return Err(_error(ErrorKind.BAD_DATA, f"unexpected: {exc!r}"))

    def _fetch(self, request: Request) -> Result[Payload, ProviderError]:
        if request.get("op", "") != "observations":
            return Err(_error(ErrorKind.BAD_DATA, "only the observations op is built"))
        series = request.get("series", "")
        parts = series.split("/")
        if len(parts) != 2 or not all(_SERIES.fullmatch(p) for p in parts):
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

    def _get_json(
        self, flow: str, key: str, start: date, end: date
    ) -> tuple[bytes, dict[str, Any]]:
        self._limiter.acquire()
        try:
            response = self._client.get(
                f"{BASE_URL}/{flow}/{key}",
                params={
                    "format": "jsondata",
                    "startPeriod": start.isoformat(),
                    "endPeriod": end.isoformat(),
                },
            )
        except httpx.TimeoutException as exc:
            raise _error(ErrorKind.UNAVAILABLE, f"timeout: {exc}") from exc
        except httpx.TransportError as exc:
            raise _error(ErrorKind.UNAVAILABLE, f"network: {exc}") from exc

        status = response.status_code
        if status == 404:
            raise _error(ErrorKind.NOT_FOUND, f"no series {flow}/{key}")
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
        flow, key = parts
        try:
            body, data = self._get_json(flow, key, start, end)
            pairs = _observation_pairs(data)
            retrieved = self._clock()
            values = tuple(
                _observation(series, period, raw, retrieved)
                for period, raw in pairs
                if start <= _period_start(period) <= end
            )
        except ProviderError as exc:
            return Err(exc)
        return Ok(Payload(values=values, raw_ref=self._raw_ref(body)))

    # ----- domain SeriesSource (economics layer) ----------------------------

    def meta(self, series_id: str) -> Result[Sequence[Observation], ProviderError]:
        return Err(_error(ErrorKind.NOT_FOUND, "ECB metadata is not built"))

    def observations(
        self, series_id: str, start: date, end: date, vintage: date | None = None
    ) -> Result[Sequence[Observation], ProviderError]:
        if vintage is not None:
            return Err(
                _error(ErrorKind.NOT_FOUND, "ECB does not publish vintages here")
            )
        request: Request = {
            "op": "observations",
            "series": series_id,
            "start": start.isoformat(),
            "end": end.isoformat(),
        }
        return values_of(call_with_retry(lambda: self.fetch(request)))


def _observation_pairs(data: dict[str, Any]) -> list[tuple[str, str | None]]:
    """Pair each observation with its period, for one series. SDMX-JSON keeps the
    periods in ``structure.dimensions.observation[0].values`` and the values in
    ``dataSets[0].series[*].observations`` as ``{index: [value, ...]}``."""
    try:
        periods = data["structure"]["dimensions"]["observation"][0]["values"]
        series_map = data["dataSets"][0]["series"]
    except (KeyError, IndexError, TypeError) as exc:
        raise _error(ErrorKind.BAD_DATA, f"SDMX-JSON layout missing: {exc}") from exc
    if not isinstance(series_map, dict) or len(series_map) != 1:
        raise _error(ErrorKind.BAD_DATA, "expected exactly one series in the response")
    (only,) = series_map.values()
    observations = only.get("observations") if isinstance(only, dict) else None
    if not isinstance(observations, dict):
        raise _error(ErrorKind.BAD_DATA, "observations missing")
    pairs: list[tuple[str, str | None]] = []
    for index, cell in observations.items():
        try:
            period = periods[int(index)]["id"]
        except (ValueError, IndexError, KeyError, TypeError) as exc:
            raise _error(
                ErrorKind.BAD_DATA, f"bad observation index {index!r}"
            ) from exc
        raw = cell[0] if isinstance(cell, list) and cell else None
        pairs.append((str(period), None if raw is None else str(raw)))
    return pairs


def _observation(
    series: str, period: str, raw: str | None, retrieved: datetime
) -> Observation:
    as_of = _period_start(period)
    if raw is None or raw == "":
        # The ECB reported no value for this period. Kept as None, never filled.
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
