"""US Treasury par yield curve adapter with FRED DGS* fallback (#78; D7, D7a, D7c).

Terms and endpoints verified 2026-12-06 (``TERMS_CHECKED``):

- Endpoint (Daily Treasury Par Yield Curve Rates, XML/Atom feed):
  https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml
  ``?data=daily_treasury_yield_curve&field_tdr_date_value_month=YYYYMM`` (one month)
  or ``field_tdr_date_value=YYYY`` (one year). Documented at
  https://home.treasury.gov/treasury-daily-interest-rate-xml-feed. GET only, no key,
  no stated rate limit. Fields (checked on a live response): ``NEW_DATE`` and
  ``BC_1MONTH``, ``BC_1_5MONTH``, ``BC_2MONTH``, ``BC_3MONTH``, ``BC_4MONTH``,
  ``BC_6MONTH``, ``BC_1YEAR``, ``BC_2YEAR``, ``BC_3YEAR``, ``BC_5YEAR``, ``BC_7YEAR``,
  ``BC_10YEAR``, ``BC_20YEAR``, ``BC_30YEAR`` (percent, bond-equivalent basis).
  Values are indicative bid-side quotes at about 3:30 PM; the curve is floored at
  zero; tenors were added over time (2M 2018, 4M 2022, 1.5M 2025), so a missing
  tenor is reported as missing, never filled.
- Fiscal Data (https://fiscaldata.treasury.gov/api-documentation/) states its data
  "is offered free, without restriction" for commercial and non-commercial use, but
  publishes no daily par curve dataset (only monthly average interest rates), so the
  spec's "Fiscal Data primary" is served by the home.treasury.gov feed above.
- home.treasury.gov states no reuse terms or automated-access policy; its robots.txt
  disallows nothing for this path. The data is a US government work. Access is
  one request per month of data, at most 1 request per second client side.
- Fallback: FRED DGS1MO ... DGS30 through
  :class:`~platform_data.adapters.fred.FredProvider`
  (terms recorded in that module). Fallback values carry the ``fallback_fred`` flag.

Series ids are ``UST_PAR:<tenor>`` (``UST_PAR:3M``, ``UST_PAR:10Y``). Every
Observation carries source, retrieved_at and as_of (the curve date).
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Final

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

PROVIDER_ID: Final = "treasury"
TERMS_CHECKED: Final = date(2026, 12, 6)
TERMS_URLS: Final = (
    "https://home.treasury.gov/treasury-daily-interest-rate-xml-feed",
    "https://fiscaldata.treasury.gov/api-documentation/",
)
BASE_URL: Final = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml"
RATE_LIMIT: Final = RateLimit(per_second=1.0)
USER_AGENT: Final = "platform-data/0.0 (personal research)"
_TIMEOUT: Final = httpx.Timeout(30.0)

CURVE_ID: Final = "UST_PAR"

#: Tenor label -> (XML field, years, FRED series or None).
TENORS: Final[dict[str, tuple[str, Decimal, str | None]]] = {
    "1M": ("BC_1MONTH", Decimal(1) / 12, "DGS1MO"),
    "1.5M": ("BC_1_5MONTH", Decimal("1.5") / 12, None),
    "2M": ("BC_2MONTH", Decimal(2) / 12, None),
    "3M": ("BC_3MONTH", Decimal(3) / 12, "DGS3MO"),
    "4M": ("BC_4MONTH", Decimal(4) / 12, None),
    "6M": ("BC_6MONTH", Decimal(6) / 12, "DGS6MO"),
    "1Y": ("BC_1YEAR", Decimal(1), "DGS1"),
    "2Y": ("BC_2YEAR", Decimal(2), "DGS2"),
    "3Y": ("BC_3YEAR", Decimal(3), "DGS3"),
    "5Y": ("BC_5YEAR", Decimal(5), "DGS5"),
    "7Y": ("BC_7YEAR", Decimal(7), "DGS7"),
    "10Y": ("BC_10YEAR", Decimal(10), "DGS10"),
    "20Y": ("BC_20YEAR", Decimal(20), "DGS20"),
    "30Y": ("BC_30YEAR", Decimal(30), "DGS30"),
}

_NS: Final = {
    "a": "http://www.w3.org/2005/Atom",
    "m": "http://schemas.microsoft.com/ado/2007/08/dataservices/metadata",
    "d": "http://schemas.microsoft.com/ado/2007/08/dataservices",
}


def series_id(tenor: str) -> str:
    return f"{CURVE_ID}:{tenor}"


def years_of(series: str) -> Decimal:
    return TENORS[series.split(":", 1)[1]][1]


def _error(kind: ErrorKind, message: str) -> ProviderError:
    return ProviderError(PROVIDER_ID, kind, message)


def _month(d: date) -> str:
    return f"{d.year:04d}{d.month:02d}"


def _months(start: date, end: date) -> list[str]:
    out, cur = [], date(start.year, start.month, 1)
    while cur <= end:
        out.append(_month(cur))
        cur = (cur.replace(day=28) + timedelta(days=4)).replace(day=1)
    return out


def parse_feed(body: bytes) -> list[tuple[date, dict[str, Decimal | None]]]:
    """Rows of (curve date, {tenor: percent or None}). Raises BAD_DATA."""
    if b"<!DOCTYPE" in body or b"<!ENTITY" in body:
        raise _error(ErrorKind.BAD_DATA, "unexpected DTD in feed")
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        raise _error(ErrorKind.BAD_DATA, f"invalid XML: {exc}") from exc
    if root.tag != f"{{{_NS['a']}}}feed":
        raise _error(ErrorKind.BAD_DATA, f"not an Atom feed: {root.tag}")
    rows = []
    for props in root.iterfind("a:entry/a:content/m:properties", _NS):
        raw_date = props.findtext("d:NEW_DATE", default="", namespaces=_NS)
        try:
            as_of = datetime.fromisoformat(raw_date).date()
        except ValueError as exc:
            raise _error(ErrorKind.BAD_DATA, f"bad NEW_DATE {raw_date!r}") from exc
        values: dict[str, Decimal | None] = {}
        for tenor, (field, _, _) in TENORS.items():
            node = props.find(f"d:{field}", _NS)
            text = (node.text or "").strip() if node is not None else ""
            null = node is not None and node.get(f"{{{_NS['m']}}}null") == "true"
            if not text or null:
                values[tenor] = None
                continue
            try:
                values[tenor] = Decimal(text)
            except InvalidOperation as exc:
                raise _error(ErrorKind.BAD_DATA, f"bad {field} {text!r}") from exc
        rows.append((as_of, values))
    return rows


class TreasuryCurveProvider:
    """Par curve from the home.treasury.gov feed. ``transport``/``clock`` injectable."""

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
            headers={"User-Agent": USER_AGENT, "Accept": "application/xml"},
        )
        self._archive = archive
        self._clock = clock
        self._limiter = (
            RateLimiter(RATE_LIMIT)
            if sleep is None
            else RateLimiter(RATE_LIMIT, sleep=sleep)
        )

    def fetch(self, request: Request) -> Result[Payload, ProviderError]:
        """Key ``month`` (YYYYMM). One Observation per curve date and tenor."""
        try:
            month = request.get("month", "")
            if len(month) != 6 or not month.isdigit():
                return Err(_error(ErrorKind.BAD_DATA, "month must be YYYYMM"))
            body = self._get(month)
            rows = parse_feed(body)
        except ProviderError as exc:
            return Err(exc)
        except Exception as exc:  # convert anything unexpected at the boundary
            return Err(_error(ErrorKind.BAD_DATA, f"unexpected: {exc!r}"))
        retrieved = self._clock()
        values = tuple(
            Observation(
                source=PROVIDER_ID,
                series=series_id(tenor),
                as_of=as_of,
                value=v,
                retrieved_at=retrieved,
                flags=frozenset() if v is not None else frozenset({"missing"}),
            )
            for as_of, tenors in rows
            for tenor, v in tenors.items()
        )
        raw_ref = (
            self._archive.store(PROVIDER_ID, body).relative_path
            if self._archive
            else None
        )
        return Ok(Payload(values=values, raw_ref=raw_ref, meta={"month": month}))

    def _get(self, month: str) -> bytes:
        self._limiter.acquire()
        params = {
            "data": "daily_treasury_yield_curve",
            "field_tdr_date_value_month": month,
        }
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
        if status == 404:
            raise _error(ErrorKind.NOT_FOUND, "HTTP 404")
        if status in (401, 403):
            raise _error(ErrorKind.TERMS, f"HTTP {status}")
        if status != 200:
            raise _error(ErrorKind.BAD_DATA, f"HTTP {status}")
        return response.content


class FredSeries:
    """The slice of FredProvider used here: ``fetch`` with series_id/start/end."""

    def fetch(self, request: Request) -> Result[Payload, ProviderError]: ...


class TreasuryCurveSource:
    """CurveSource: Treasury feed first; FRED DGS* tenors when it fails."""

    def __init__(
        self, primary: TreasuryCurveProvider, fallback: FredSeries | None = None
    ) -> None:
        self._primary = primary
        self._fallback = fallback

    def curve(
        self, curve_id: str, as_of: date
    ) -> Result[Sequence[Observation], ProviderError]:
        """The par curve for ``as_of`` (percent). Returns Err when neither source has
        that date (NOT_FOUND), so no other date is substituted silently."""
        if curve_id != CURVE_ID:
            return Err(_error(ErrorKind.NOT_FOUND, f"unknown curve {curve_id!r}"))
        result = call_with_retry(lambda: self._primary.fetch({"month": _month(as_of)}))
        primary_error: ProviderError | None = None
        if isinstance(result, Ok):
            rows = [o for o in result.value.values if o.as_of == as_of]
            if rows:
                return Ok(rows)
            primary_error = _error(
                ErrorKind.NOT_FOUND, f"no Treasury curve for {as_of}"
            )
        else:
            primary_error = result.error
        if self._fallback is None:
            return Err(primary_error)
        return self._from_fred(as_of, primary_error)

    def _from_fred(
        self, as_of: date, cause: ProviderError
    ) -> Result[Sequence[Observation], ProviderError]:
        out: list[Observation] = []
        assert self._fallback is not None
        for tenor, (_, _, fred_id) in TENORS.items():
            if fred_id is None:
                continue
            request = {
                "series_id": fred_id,
                "start": as_of.isoformat(),
                "end": as_of.isoformat(),
            }
            result = call_with_retry(lambda r=request: self._fallback.fetch(r))
            if isinstance(result, Err):
                return Err(result.error)
            for o in result.value.values:
                if o.as_of == as_of:
                    out.append(
                        Observation(
                            source=o.source,
                            series=series_id(tenor),
                            as_of=o.as_of,
                            value=o.value,
                            retrieved_at=o.retrieved_at,
                            vintage=o.vintage,
                            flags=o.flags | {"fallback_fred"},
                        )
                    )
        if not any(o.value is not None for o in out):
            return Err(
                _error(ErrorKind.NOT_FOUND, f"no curve for {as_of} ({cause.message})")
            )
        return Ok(out)
