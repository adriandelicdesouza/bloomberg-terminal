"""CFTC Commitments of Traders adapter (issue #91; spec 05, D7 and D7c).

Source: CFTC Public Reporting Environment (Socrata). Dataset ``gpe5-46if``
(Traders in Financial Futures, futures only), queried through the public endpoint
``https://publicreporting.cftc.gov/resource/gpe5-46if.json``.

Verified 2026-12-06 (``TERMS_CHECKED``) against:

- https://www.cftc.gov/MarketReports/CommitmentsofTraders/index.htm: the CFTC
  provides the Public Reporting API so users can query and export the data.
- https://publicreporting.cftc.gov/stories/s/inwp-fmhz (PRE FAQ 13): no tokens are
  issued, no numeric limit is published, and the API should work without a token
  "as long as you are not overusing" it.

No token is used. Rate limit used: 1 request per second, enforced client side. The
CFTC publishes no numeric limit, so this is a conservative self-imposed ceiling.
Historical reports are not revised after publication (FAQ 6), so ``vintage`` is unset.

Contract: ``fetch({"market": <cftc_contract_market_code>, "weeks": "<n>"})`` returns the
latest ``n`` weekly reports (default 1, max 52) as observations. Each report contributes
one observation per series ``cot.<market>.<key>`` (see ``SERIES_COLUMNS``) with
``as_of`` set to the report's Tuesday. Missing source values are kept as ``None`` with
the ``missing`` flag. Reports older than ``STALE_AFTER_DAYS`` get the ``stale`` flag.

Errors: transport failure and HTTP 5xx map to UNAVAILABLE; 429 to RATE_LIMITED; 403 to
TERMS; 404, an empty result, or an invalid request to NOT_FOUND; anything unparseable to
BAD_DATA. Nothing is raised to the caller.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation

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
from platform_data.records import CotRow
from platform_data.result import Err, Ok, Result

TERMS_CHECKED = date(2026, 12, 6)
TERMS_URLS: tuple[str, ...] = (
    "https://www.cftc.gov/MarketReports/CommitmentsofTraders/index.htm",
    "https://publicreporting.cftc.gov/stories/s/inwp-fmhz",
)
RATE_LIMIT = RateLimit(per_second=1.0)

PROVIDER_ID = "cftc"
DATASET_ID = "gpe5-46if"
ENDPOINT = f"https://publicreporting.cftc.gov/resource/{DATASET_ID}.json"
USER_AGENT = "platform-data/0.0.0 (research client; no personal data)"
MAX_WEEKS = 52
STALE_AFTER_DAYS = 21

#: series key -> source column. The series name is ``cot.<market>.<key>``.
SERIES_COLUMNS: Mapping[str, str] = {
    "open_interest": "open_interest_all",
    "dealer.long": "dealer_positions_long_all",
    "dealer.short": "dealer_positions_short_all",
    "asset_mgr.long": "asset_mgr_positions_long",
    "asset_mgr.short": "asset_mgr_positions_short",
    "lev_money.long": "lev_money_positions_long",
    "lev_money.short": "lev_money_positions_short",
    "other_rept.long": "other_rept_positions_long",
    "other_rept.short": "other_rept_positions_short",
    "nonrept.long": "nonrept_positions_long_all",
    "nonrept.short": "nonrept_positions_short_all",
    "traders.total": "traders_tot_all",
}

_MARKET = re.compile(r"^[A-Z0-9]{1,10}$")
_DATE_PREFIX = re.compile(r"^\d{4}-\d{2}-\d{2}")


class _BadData(Exception):
    """Internal: one row could not be parsed or failed validation."""


class CftcCotAdapter:
    id = PROVIDER_ID
    terms_checked = TERMS_CHECKED
    rate_limit = RATE_LIMIT

    def __init__(
        self,
        transport: httpx.BaseTransport | None = None,
        *,
        archive: RawArchive | None = None,
        limiter: RateLimiter | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._client = httpx.Client(
            transport=transport,
            timeout=30.0,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        )
        self._archive = archive
        self._limiter = limiter or RateLimiter(RATE_LIMIT)
        self._clock = clock

    def fetch(self, request: Request) -> Result[Payload, ProviderError]:
        market = request.get("market", "").strip()
        if not _MARKET.fullmatch(market):
            return self._err(ErrorKind.NOT_FOUND, "invalid market code")
        try:
            weeks = int(request.get("weeks", "1"))
        except ValueError:
            return self._err(ErrorKind.NOT_FOUND, "invalid weeks value")
        if not 1 <= weeks <= MAX_WEEKS:
            return self._err(ErrorKind.NOT_FOUND, "weeks out of range")

        params = {
            "$where": f"cftc_contract_market_code='{market}'",
            "$order": "report_date_as_yyyy_mm_dd DESC",
            "$limit": str(weeks),
        }
        self._limiter.acquire()
        try:
            response = self._client.get(ENDPOINT, params=params)
        except httpx.TransportError as exc:
            return self._err(ErrorKind.UNAVAILABLE, type(exc).__name__)

        status = response.status_code
        if status == 429:
            return self._err(ErrorKind.RATE_LIMITED, "HTTP 429")
        if status == 403:
            return self._err(ErrorKind.TERMS, "HTTP 403: access refused")
        if status == 404:
            return self._err(ErrorKind.NOT_FOUND, "dataset or endpoint not found")
        if status != 200:
            return self._err(ErrorKind.UNAVAILABLE, f"HTTP {status}")

        try:
            rows = json.loads(response.content)
        except ValueError:
            return self._err(ErrorKind.BAD_DATA, "body is not JSON")
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            return self._err(ErrorKind.BAD_DATA, "unexpected JSON shape")
        if not rows:
            return self._err(ErrorKind.NOT_FOUND, f"no reports for market {market}")

        retrieved_at = self._clock()
        observations: list[Observation] = []
        try:
            for row in rows:
                observations.extend(self._row_observations(row, market, retrieved_at))
        except _BadData as exc:
            return self._err(ErrorKind.BAD_DATA, str(exc))

        raw_ref = None
        if self._archive is not None:
            raw_ref = self._archive.store(PROVIDER_ID, response.content).relative_path
        return Ok(
            Payload(
                values=tuple(observations),
                raw_ref=raw_ref,
                meta={
                    "dataset": DATASET_ID,
                    "market": market,
                    "reports": str(len(rows)),
                },
            )
        )

    def _row_observations(
        self, row: dict[str, object], market: str, retrieved_at: datetime
    ) -> list[Observation]:
        if str(row.get("cftc_contract_market_code", "")).strip() != market:
            raise _BadData("row market does not match request")
        raw_date = str(row.get("report_date_as_yyyy_mm_dd", ""))
        if not _DATE_PREFIX.match(raw_date):
            raise _BadData("report date missing or malformed")
        as_of = date.fromisoformat(raw_date[:10])
        stale = (retrieved_at.date() - as_of).days > STALE_AFTER_DAYS

        out: list[Observation] = []
        for key, column in SERIES_COLUMNS.items():
            raw = row.get(column)
            flags: set[str] = set()
            if raw is None or str(raw).strip() == "":
                value = None
                flags.add("missing")
            else:
                try:
                    value = Decimal(str(raw).strip())
                except InvalidOperation as exc:
                    raise _BadData(f"non-numeric value in {column}") from exc
            if stale:
                flags.add("stale")
            out.append(
                Observation(
                    source=PROVIDER_ID,
                    series=f"cot.{market}.{key}",
                    as_of=as_of,
                    value=value,
                    retrieved_at=retrieved_at,
                    flags=frozenset(flags),
                )
            )
        return out

    # ----------------------------------------------------- PositioningSource

    def cot(self, market: str) -> Result[Sequence[CotRow], ProviderError]:
        """The latest weekly report for ``market``, as one CotRow per report date.

        Built on :meth:`fetch` with the default ``weeks`` of 1.
        """
        result = self.fetch({"market": market})
        if isinstance(result, Err):
            return result
        prefix = f"cot.{market}."
        by_date: dict[date, list[Observation]] = {}
        for obs in result.value.values:
            by_date.setdefault(obs.as_of, []).append(obs)
        rows = tuple(
            CotRow(
                source=PROVIDER_ID,
                market=market,
                as_of=as_of,
                retrieved_at=obs[0].retrieved_at,
                positions={o.series.removeprefix(prefix): o.value for o in obs},
                flags=frozenset().union(*(o.flags for o in obs)),
            )
            for as_of, obs in by_date.items()
        )
        return Ok(rows)

    @staticmethod
    def _err(kind: ErrorKind, message: str) -> Err[ProviderError]:
        return Err(ProviderError(PROVIDER_ID, kind, message))
