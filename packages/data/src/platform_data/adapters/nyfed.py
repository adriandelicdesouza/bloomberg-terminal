"""NY Fed reference rates adapter (EFFR, SOFR). Issue #79, spec 05 "Per-source notes".

Implements :class:`platform_data.interfaces.SeriesSource` (``EFFR``, ``SOFR``) and
:class:`platform_data.interfaces.RateProbSource` (not supported: see ``fomc``), and the
:class:`platform_data.provider.Provider` boundary through :meth:`NyFedAdapter.fetch`.

Source: NY Fed Markets Data API, public, no key.
Endpoints used (GET, JSON, ``refRates`` list, percent units):
    /api/rates/unsecured/effr/last/{n}.json
    /api/rates/secured/sofr/last/{n}.json
    /api/rates/{unsecured|secured}/{effr|sofr}/search.json?startDate=&endDate=&type=rate

Verified 2026-12-06 (``TERMS_CHECKED``):
- Terms of Use: https://www.newyorkfed.org/privacy/termsofuse . Automated access is
  permitted provided it does not disable, damage or interfere with the site. Content
  may be redistributed only with the same terms and attribution. Reference rate names
  may describe a product with a non-affiliation disclaimer.
- Markets Data API page: https://markets.newyorkfed.org/static/docs/markets-api.html
- No rate limit is published. ``RATE_LIMIT`` below is a conservative client-side choice.
- Unknown series return HTTP 400 with an empty body (recorded; mapped to ``not_found``).

Failures are classified with :class:`platform_data.provider.ErrorKind`. Values are
``Decimal`` in percent. Observations carry ``source="nyfed"`` and ``as_of`` set to the
effective date. ``vintage`` is always ``None`` (the API has no vintages).
"""

from __future__ import annotations

import json
import random
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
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
from platform_data.ratelimit import RateLimiter
from platform_data.result import Err, Ok, Result
from platform_data.retry import RetryPolicy, call_with_retry

TERMS_CHECKED: date = date(2026, 12, 6)
TERMS_URLS: tuple[str, ...] = (
    "https://www.newyorkfed.org/privacy/termsofuse",
    "https://markets.newyorkfed.org/static/docs/markets-api.html",
)
RATE_LIMIT = RateLimit(per_second=1.0)

PROVIDER_ID = "nyfed"
BASE_URL = "https://markets.newyorkfed.org"

# series id -> (market segment in the URL, rate code in the URL)
_SERIES: dict[str, tuple[str, str]] = {
    "EFFR": ("unsecured", "effr"),
    "SOFR": ("secured", "sofr"),
}

#: Keys of a fetch request. ``op`` is ``latest`` (needs ``series``, optional ``n``)
#: or ``range`` (needs ``series``, ``start`` and ``end`` as ISO dates).
_NO_VALUE_FLAG = "missing"


@dataclass(frozen=True, slots=True)
class _Row:
    as_of: date
    value: Decimal | None


class NyFedAdapter:
    """Provider and SeriesSource for NY Fed reference rates."""

    id = PROVIDER_ID
    terms_checked = TERMS_CHECKED
    rate_limit = RATE_LIMIT

    def __init__(
        self,
        client: httpx.Client,
        *,
        limiter: RateLimiter | None = None,
        retry: RetryPolicy | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], None] = lambda _s: None,
        rng: random.Random | None = None,
    ) -> None:
        self._client = client
        self._limiter = limiter or RateLimiter(RATE_LIMIT)
        self._retry = retry or RetryPolicy()
        self._clock = clock
        self._sleep = sleep
        self._rng = rng or random.Random()

    # ------------------------------------------------------------ Provider

    def fetch(self, request: Request) -> Result[Payload, ProviderError]:
        """Dispatch a request mapping. Never raises for provider failures."""
        try:
            series = _require_series(request.get("series", ""))
            op = request.get("op", "")
            if op == "latest":
                n = request.get("n", "1")
                if not n.isdigit() or int(n) < 1 or int(n) > 100:
                    return Err(_err(ErrorKind.BAD_DATA, f"invalid n {n!r}"))
                path = _latest_path(series, int(n))
                params: dict[str, str] = {}
            elif op == "range":
                start = _parse_date(request.get("start", ""))
                end = _parse_date(request.get("end", ""))
                if end < start:
                    return Err(_err(ErrorKind.BAD_DATA, "end before start"))
                path = _search_path(series)
                params = {
                    "startDate": start.isoformat(),
                    "endDate": end.isoformat(),
                    "type": "rate",
                }
            else:
                return Err(_err(ErrorKind.BAD_DATA, f"unknown op {op!r}"))
            rows = self._rows(series, path, params)
        except ProviderError as exc:
            return Err(exc)
        if isinstance(rows, Err):
            return rows
        observations = tuple(self._observation(series, r) for r in rows.value)
        return Ok(Payload(values=observations, meta={"units": "percent"}))

    # ----------------------------------------------------------- SeriesSource

    def meta(self, series_id: str) -> Result[Sequence[Observation], ProviderError]:
        """Latest published observation for ``series_id``, as a one-item sequence."""
        result = self.fetch({"series": series_id, "op": "latest"})
        if isinstance(result, Err):
            return result
        if not result.value.values:
            return Err(_err(ErrorKind.BAD_DATA, "no observations"))
        return Ok(result.value.values[:1])

    def observations(
        self, series_id: str, start: date, end: date, vintage: date | None = None
    ) -> Result[Sequence[Observation], ProviderError]:
        """Rows in ``[start, end]``, ascending.

        The NY Fed API has no vintages, so a non-None ``vintage`` is Err(BAD_DATA).
        """
        if vintage is not None:
            return Err(_err(ErrorKind.BAD_DATA, "no vintages"))
        result = self.fetch(
            {
                "series": series_id,
                "op": "range",
                "start": start.isoformat(),
                "end": end.isoformat(),
            }
        )
        if isinstance(result, Err):
            return result
        return Ok(sorted(result.value.values, key=lambda o: o.as_of))

    # ------------------------------------------------------- RateProbSource

    def fomc(self, meeting: str) -> Result[Sequence[Observation], ProviderError]:
        """Not supported. NY Fed reference rates are realised rates, not FOMC
        probabilities. Returns Err(NOT_FOUND) so callers fall back to another source."""
        return Err(
            _err(
                ErrorKind.NOT_FOUND,
                f"no FOMC probabilities for {meeting!r} from NY Fed reference rates",
            )
        )

    # ------------------------------------------------------------ internals

    def _rows(
        self, series: str, path: str, params: Mapping[str, str]
    ) -> Result[list[_Row], ProviderError]:
        def attempt() -> Result[list[_Row], ProviderError]:
            self._limiter.acquire()
            return self._get_rows(series, path, params)

        return call_with_retry(attempt, self._retry, sleep=self._sleep, rng=self._rng)

    def _get_rows(
        self, series: str, path: str, params: Mapping[str, str]
    ) -> Result[list[_Row], ProviderError]:
        try:
            response = self._client.get(path, params=dict(params))
        except httpx.HTTPError as exc:
            return Err(_err(ErrorKind.UNAVAILABLE, type(exc).__name__))
        except Exception as exc:  # converted, never propagated
            return Err(_err(ErrorKind.UNAVAILABLE, type(exc).__name__))

        status = response.status_code
        if status == 429:
            return Err(_err(ErrorKind.RATE_LIMITED, "HTTP 429"))
        if status in (400, 404) and not response.content:
            return Err(_err(ErrorKind.NOT_FOUND, f"HTTP {status}, unknown series"))
        if status == 404:
            return Err(_err(ErrorKind.NOT_FOUND, "HTTP 404"))
        if status in (401, 403):
            return Err(_err(ErrorKind.TERMS, f"HTTP {status}, access refused"))
        if status >= 500:
            return Err(_err(ErrorKind.UNAVAILABLE, f"HTTP {status}"))
        if status != 200:
            return Err(_err(ErrorKind.BAD_DATA, f"HTTP {status}"))

        try:
            body = json.loads(response.content, parse_float=Decimal)
        except (ValueError, UnicodeDecodeError):
            return Err(_err(ErrorKind.BAD_DATA, "response is not JSON"))
        return _parse_rows(body, series)

    def _observation(self, series: str, row: _Row) -> Observation:
        flags = frozenset({_NO_VALUE_FLAG}) if row.value is None else frozenset()
        return Observation(
            source=PROVIDER_ID,
            series=series,
            as_of=row.as_of,
            value=row.value,
            retrieved_at=self._clock(),
            vintage=None,
            flags=flags,
        )


# ---------------------------------------------------------------- parsing


def _parse_rows(body: Any, series: str) -> Result[list[_Row], ProviderError]:
    if not isinstance(body, dict) or not isinstance(body.get("refRates"), list):
        return Err(_err(ErrorKind.BAD_DATA, "missing refRates list"))
    rows: list[_Row] = []
    for item in body["refRates"]:
        if not isinstance(item, dict):
            return Err(_err(ErrorKind.BAD_DATA, "refRates item is not an object"))
        if item.get("type") != series:
            return Err(
                _err(ErrorKind.BAD_DATA, f"unexpected type {item.get('type')!r}")
            )
        try:
            as_of = _parse_date(str(item.get("effectiveDate", "")))
        except ProviderError as exc:
            return Err(exc)
        raw = item.get("percentRate")
        if raw is None:
            value: Decimal | None = None
        else:
            if isinstance(raw, bool) or not isinstance(raw, (int, float, Decimal)):
                return Err(_err(ErrorKind.BAD_DATA, "percentRate is not numeric"))
            try:
                value = Decimal(str(raw))
            except InvalidOperation:
                return Err(_err(ErrorKind.BAD_DATA, "percentRate is not numeric"))
        rows.append(_Row(as_of=as_of, value=value))
    return Ok(rows)


def _parse_date(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise _err(ErrorKind.BAD_DATA, f"invalid date {text!r}") from exc


def _require_series(series: str) -> str:
    if series not in _SERIES:
        raise _err(ErrorKind.NOT_FOUND, f"unknown series {series!r}")
    return series


def _latest_path(series: str, n: int) -> str:
    segment, code = _SERIES[series]
    return f"/api/rates/{segment}/{code}/last/{n}.json"


def _search_path(series: str) -> str:
    segment, code = _SERIES[series]
    return f"/api/rates/{segment}/{code}/search.json"


def _err(kind: ErrorKind, message: str) -> ProviderError:
    return ProviderError(PROVIDER_ID, kind, message)
