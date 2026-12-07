"""FRED adapter: keyless CSV, FRED API and ALFRED vintages (issue #75; D7, D7a, C14).

Terms and endpoints verified 2026-12-06 (``TERMS_CHECKED``):

- Terms of use: https://fred.stlouisfed.org/docs/api/terms_of_use.html
  The API requires a key. The terms do not forbid automated access but forbid
  unreasonable bandwidth. Copyrighted third-party series need the data owner's
  permission for uses beyond personal use. An application offered to other users must
  show: "This product uses the FRED® API but is not endorsed or certified by the
  Federal Reserve Bank of St. Louis." and link to the terms.
- API observations and ALFRED vintages (``realtime_start``/``realtime_end``):
  https://fred.stlouisfed.org/docs/api/fred/series_observations.html
- Keyless CSV (C14): https://fred.stlouisfed.org/graph/fredgraph.csv?id=<SERIES>
  Header ``observation_date,<SERIES>``; missing values are empty fields.

Rate limit used: 1 request per second, client side (``RATE_LIMIT``). The docs state no
fixed requests-per-minute number and say the Fed may set limits at any time.

Credentials: the key is read from env ``FRED_API_KEY`` or from the file
``fred_api_key`` in ``PLATFORM_SECRETS_DIR`` (see :func:`load_api_key`). It is never
logged, stored in an Observation or included in error messages. Without a key the
keyless CSV path is used, and API-only requests (vintages) return
``Err(ErrorKind.UNAVAILABLE)``.

Request keys: ``series_id`` (required), ``start`` and ``end`` (ISO dates, optional),
``vintage`` (ISO date, API only). Every Observation carries source, retrieved_at and
as_of, plus ``vintage`` for ALFRED reads. A missing value is returned as
``value=None`` with the ``missing`` flag. It is never filled.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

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

TERMS_CHECKED = date(2026, 12, 6)
TERMS_URLS = (
    "https://fred.stlouisfed.org/docs/api/terms_of_use.html",
    "https://fred.stlouisfed.org/docs/api/fred/series_observations.html",
    "https://fred.stlouisfed.org/graph/fredgraph.csv",
)
RATE_LIMIT = RateLimit(per_second=1.0)

PROVIDER_ID = "fred"
CSV_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"
API_URL = "https://api.stlouisfed.org/fred/series/observations"
KEY_ENV = "FRED_API_KEY"
KEY_FILE = "fred_api_key"
SECRETS_DIR_ENV = "PLATFORM_SECRETS_DIR"

_SERIES_ID = re.compile(r"^[A-Za-z0-9_]{1,64}$")
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def load_api_key(
    env: Mapping[str, str] | None = None, secrets_dir: Path | None = None
) -> str | None:
    """Return the FRED API key from env or the secrets directory, or ``None``.

    Env ``FRED_API_KEY`` wins. Otherwise the first line of
    ``${PLATFORM_SECRETS_DIR}/fred_api_key`` is used. Missing or empty values give
    ``None``, which selects the keyless CSV path.
    """
    environ = os.environ if env is None else env
    key = environ.get(KEY_ENV, "").strip()
    if key:
        return key
    if secrets_dir is None:
        raw = environ.get(SECRETS_DIR_ENV, "").strip()
        if not raw:
            return None
        secrets_dir = Path(raw)
    try:
        text = (secrets_dir / KEY_FILE).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return text or None


@dataclass(frozen=True, slots=True)
class _Query:
    series_id: str
    start: date | None
    end: date | None
    vintage: date | None


def _parse_query(request: Request) -> _Query | ProviderError:
    series_id = request.get("series_id", "")
    if not _SERIES_ID.fullmatch(series_id):
        return ProviderError(
            PROVIDER_ID, ErrorKind.BAD_DATA, "invalid series_id in request"
        )
    parsed: dict[str, date | None] = {}
    for name in ("start", "end", "vintage"):
        raw = request.get(name)
        if raw is None or raw == "":
            parsed[name] = None
            continue
        if not _ISO_DATE.fullmatch(raw):
            return ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, f"bad {name} date")
        try:
            parsed[name] = date.fromisoformat(raw)
        except ValueError:
            return ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, f"bad {name} date")
    return _Query(series_id, parsed["start"], parsed["end"], parsed["vintage"])


def _parse_value(raw: str) -> tuple[Decimal | None, frozenset[str]]:
    """``.`` (API) or an empty field (CSV) is a missing value. Raises ValueError."""
    text = raw.strip()
    if text in ("", "."):
        return None, frozenset({"missing"})
    value = Decimal(text)
    if not value.is_finite():
        raise ValueError("non-finite value")
    return value, frozenset()


class FredProvider:
    """FRED provider. Uses the API when a key is given, otherwise keyless CSV."""

    id = PROVIDER_ID
    terms_checked = TERMS_CHECKED
    rate_limit = RATE_LIMIT

    def __init__(
        self,
        *,
        api_key: str | None = None,
        transport: httpx.BaseTransport | None = None,
        archive: RawArchive | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        limiter: RateLimiter | None = None,
    ) -> None:
        self._api_key = api_key or None
        self._client = httpx.Client(transport=transport, timeout=30.0)
        self._archive = archive
        self._clock = clock
        self._limiter = limiter or RateLimiter(RATE_LIMIT)

    @property
    def mode(self) -> str:
        return "api" if self._api_key else "csv"

    def fetch(self, request: Request) -> Result[Payload, ProviderError]:
        query = _parse_query(request)
        if isinstance(query, ProviderError):
            return Err(query)
        if query.vintage is not None and self._api_key is None:
            return Err(
                ProviderError(
                    PROVIDER_ID,
                    ErrorKind.UNAVAILABLE,
                    "vintages need the FRED API key (not configured)",
                )
            )
        try:
            if self._api_key is None:
                return self._fetch_csv(query)
            return self._fetch_api(query)
        except httpx.TransportError as exc:
            return Err(
                ProviderError(PROVIDER_ID, ErrorKind.UNAVAILABLE, type(exc).__name__)
            )

    # ------------------------------------------------------- SeriesSource

    def meta(self, series_id: str) -> Result[Sequence[Observation], ProviderError]:
        """Latest observation for ``series_id``, as a one-item sequence. Reads the
        full series from ``fetch`` and keeps the newest date."""
        result = self.fetch({"series_id": series_id})
        if isinstance(result, Err):
            return result
        if not result.value.values:
            return Err(self._bad("no observations"))
        return Ok((max(result.value.values, key=lambda o: o.as_of),))

    def observations(
        self,
        series_id: str,
        start: date,
        end: date,
        vintage: date | None = None,
    ) -> Result[Sequence[Observation], ProviderError]:
        """Rows in ``[start, end]``, ascending. A ``vintage`` needs the API key."""
        request: dict[str, str] = {
            "series_id": series_id,
            "start": start.isoformat(),
            "end": end.isoformat(),
        }
        if vintage is not None:
            request["vintage"] = vintage.isoformat()
        result = self.fetch(request)
        if isinstance(result, Err):
            return result
        return Ok(tuple(sorted(result.value.values, key=lambda o: o.as_of)))

    # ------------------------------------------------------------------ CSV

    def _fetch_csv(self, q: _Query) -> Result[Payload, ProviderError]:
        params: dict[str, str] = {"id": q.series_id}
        if q.start:
            params["cosd"] = q.start.isoformat()
        if q.end:
            params["coed"] = q.end.isoformat()
        self._limiter.acquire()
        response = self._client.get(CSV_URL, params=params)
        failure = self._status_error(response.status_code, None)
        if failure is not None:
            return Err(failure)
        body = response.content
        raw_ref = self._archive_body(body)
        retrieved_at = self._clock()
        try:
            text = body.decode("utf-8")
            reader = csv.reader(io.StringIO(text))
            header = next(reader, None)
            if header != ["observation_date", q.series_id]:
                return Err(self._bad("unexpected CSV header"))
            values: list[Observation] = []
            for row in reader:
                if not row or row == [""]:
                    continue
                if len(row) != 2:
                    return Err(self._bad("CSV row with wrong field count"))
                as_of = date.fromisoformat(row[0])
                value, flags = _parse_value(row[1])
                values.append(
                    Observation(
                        source=PROVIDER_ID,
                        series=q.series_id,
                        as_of=as_of,
                        value=value,
                        retrieved_at=retrieved_at,
                        flags=flags,
                    )
                )
        except (UnicodeDecodeError, ValueError, InvalidOperation):
            return Err(self._bad("unparseable CSV value or date"))
        if not values:
            return Err(self._bad("CSV contained no observation rows"))
        return Ok(Payload(values=tuple(values), raw_ref=raw_ref, meta={"mode": "csv"}))

    # ------------------------------------------------------------------ API

    def _fetch_api(self, q: _Query) -> Result[Payload, ProviderError]:
        params: dict[str, str] = {
            "series_id": q.series_id,
            "api_key": self._api_key or "",
            "file_type": "json",
            "units": "lin",
        }
        if q.start:
            params["observation_start"] = q.start.isoformat()
        if q.end:
            params["observation_end"] = q.end.isoformat()
        if q.vintage:
            params["realtime_start"] = q.vintage.isoformat()
            params["realtime_end"] = q.vintage.isoformat()
        self._limiter.acquire()
        response = self._client.get(API_URL, params=params)
        failure = self._status_error(response.status_code, response)
        if failure is not None:
            return Err(failure)
        body = response.content
        raw_ref = self._archive_body(body)
        retrieved_at = self._clock()
        try:
            doc = json.loads(body)
            rows = doc["observations"]
            values: list[Observation] = []
            for row in rows:
                value, flags = _parse_value(str(row["value"]))
                vintage = (
                    date.fromisoformat(row["realtime_start"]) if q.vintage else None
                )
                values.append(
                    Observation(
                        source=PROVIDER_ID,
                        series=q.series_id,
                        as_of=date.fromisoformat(row["date"]),
                        value=value,
                        retrieved_at=retrieved_at,
                        vintage=vintage,
                        flags=flags,
                    )
                )
        except (ValueError, KeyError, TypeError, InvalidOperation):
            return Err(self._bad("unparseable API observations"))
        return Ok(
            Payload(
                values=tuple(values),
                raw_ref=raw_ref,
                meta={"mode": "api", "units": "lin"},
            )
        )

    # -------------------------------------------------------------- helpers

    def _archive_body(self, body: bytes) -> str | None:
        if self._archive is None:
            return None
        return self._archive.store(PROVIDER_ID, body).relative_path

    def _status_error(
        self, status: int, response: httpx.Response | None
    ) -> ProviderError | None:
        if status == 200:
            return None
        if status == 429:
            return ProviderError(PROVIDER_ID, ErrorKind.RATE_LIMITED, "HTTP 429")
        if status == 404:
            return ProviderError(PROVIDER_ID, ErrorKind.NOT_FOUND, "unknown series")
        if status >= 500:
            return ProviderError(PROVIDER_ID, ErrorKind.UNAVAILABLE, f"HTTP {status}")
        if response is not None and status == 400:
            message = self._api_error_message(response)
            if message is not None:
                return message
        return ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, f"HTTP {status}")

    def _api_error_message(self, response: httpx.Response) -> ProviderError | None:
        try:
            text = str(json.loads(response.content).get("error_message", ""))
        except (ValueError, AttributeError):
            return None
        lowered = text.lower()
        if "api_key" in lowered:
            # Never echo the message: it may describe the key. Classify only.
            return ProviderError(
                PROVIDER_ID, ErrorKind.TERMS, "API key rejected or not registered"
            )
        if "does not exist" in lowered:
            return ProviderError(PROVIDER_ID, ErrorKind.NOT_FOUND, "unknown series")
        return None

    @staticmethod
    def _bad(message: str) -> ProviderError:
        return ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, message)


# ------------------------------------------------------------ VolIndexSource

#: Cboe volatility indices carried by FRED, keyed by the platform index id. FRED
#: publishes Cboe's closing values as the Cboe-licensed series ``VIXCLS`` and
#: ``VXVCLS`` (Cboe's 3-month index, called VIX3M, formerly VXV). Verified on
#: fred.stlouisfed.org 2026-12-07. FRED does not carry VIX9D, VIX6M or SKEW.
VOL_INDEX_SERIES: Mapping[str, str] = {"VIX": "VIXCLS", "VIX3M": "VXVCLS"}

#: Cboe indices the platform tracks but FRED does not carry. Shown as unavailable.
VOL_INDEX_NOT_ON_FRED: frozenset[str] = frozenset({"VIX9D", "VIX6M", "SKEW"})


class FredVolIndexSource:
    """``VolIndexSource`` (D39) served from FRED. No Cboe adapter exists.

    Cboe terms (checked 2026-12-07, https://www.cboe.com/terms section 2 and
    https://www.cboe.com/use-of-content) limit personal use to viewing, printing or
    downloading one copy. Storing the data in an electronic retrieval system needs
    prior written consent. Use of Cboe content also needs a signed licence. The
    platform archives and stores values, so it cannot pull Cboe's own downloads.
    Cboe data is used here only as FRED republishes it.

    ``daily(index)`` returns the full FRED series for a mapped index, ascending. Each
    Observation keeps ``source="fred"`` and the FRED series id, so provenance names
    the route taken. Missing FRED values stay ``value=None`` with the ``missing`` flag.

    An index FRED does not carry (VIX9D, VIX6M, SKEW) or an unknown id returns
    ``Err(ProviderError)`` with ``ErrorKind.NOT_FOUND``. Values are never estimated or
    filled. ``NOT_FOUND`` is used because the gap is permanent. It is never retried,
    unlike ``UNAVAILABLE``, which is for transient failures.
    """

    def __init__(self, fred: FredProvider) -> None:
        self._fred = fred

    def daily(self, index: str) -> Result[Sequence[Observation], ProviderError]:
        series = VOL_INDEX_SERIES.get(index)
        if series is None:
            if index in VOL_INDEX_NOT_ON_FRED:
                message = (
                    f"{index} is not carried by FRED (Cboe index, shown unavailable)"
                )
            else:
                message = f"unknown volatility index {index!r}"
            return Err(ProviderError(PROVIDER_ID, ErrorKind.NOT_FOUND, message))
        result = self._fred.fetch({"series_id": series})
        if isinstance(result, Err):
            return result
        return Ok(tuple(sorted(result.value.values, key=lambda o: o.as_of)))
