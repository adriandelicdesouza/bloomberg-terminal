"""Job: prediction-market prices and FOMC probabilities (D20, issue #143, pred part).

Refreshes every market registered in ``econ.pred_markets`` from Kalshi and Polymarket
and upserts one price row per market and slot into ``econ.pred_prices`` on
``(market_id, ts)``. For every registered ``WIRP`` event it also stores the venue's
FOMC probabilities in ``econ.fomc_probabilities`` on ``(meeting_date, source, ts)``.
``ts`` is the scheduled slot (UTC), so a rerun of the same slot updates rows in place
and duplicates nothing (spec 05 key: market, ts bucket).

Venue mapping to P(cut), P(hold), P(hike):

* Polymarket "Fed Decision" markets are classified by slug (decrease, no change,
  increase) and their YES prices are summed per class.
* Kalshi KXFED markets are P(upper bound > threshold). With the current upper bound U
  (latest ``DFEDTARU`` row in ``econ.observations``): P(hike) = P(> U),
  P(cut) = 1 - P(> U - 0.25), P(hold) = P(> U - 0.25) - P(> U). Without U, or without
  both thresholds, the three values are stored as NULL (unavailable), never guessed.

Backfill (``--from``/``--to``, at most 30 days): neither venue offers price history
through these adapters, so a backfill re-reads the markets that were open in the window
and stamps the rows with the real slot. It never back-dates a price. The run records a
``missing`` flag saying so.

Data-quality flags go to ``jobs.data_quality``: ``missing`` (venue reported no value),
``conflict`` (probabilities do not sum to about 1) and ``venue_gap`` (Kalshi and
Polymarket P(cut) differ by more than 5 points, spec 05). Errors follow spec 05:
``terms`` stops the run, ``unavailable`` and ``rate_limited`` are transient (the other
venue is still written first), anything else fails the run.

Kalshi storage is allowed by owner decision D52 (personal, low volume, read only).
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Any

import psycopg
from platform_data.adapters.kalshi import KalshiSource
from platform_data.adapters.polymarket import PolymarketSource
from platform_data.provider import ErrorKind, Observation, ProviderError
from platform_data.result import Err

from app.worker.config import conninfo
from app.worker.jobs import Job, TransientError, register, slot_key
from app.worker.quality import record_flags

NAME = "pred_refresh"
MAX_BACKFILL_DAYS = 30
VENUE_GAP = Decimal("0.05")
SUM_TOLERANCE = Decimal("0.05")
STEP = Decimal("0.25")
_THRESHOLD = re.compile(r"-T(\d+(?:\.\d+)?)$")

UPSERT_PRICE = """
INSERT INTO econ.pred_prices (market_id, ts, yes_price, source, retrieved_at)
VALUES (%s, %s, %s, %s, %s)
ON CONFLICT (market_id, ts) DO UPDATE
SET yes_price = EXCLUDED.yes_price, source = EXCLUDED.source,
    retrieved_at = EXCLUDED.retrieved_at
"""

UPSERT_FOMC = """
INSERT INTO econ.fomc_probabilities
    (meeting_date, ts, p_cut, p_hold, p_hike, source, retrieved_at)
VALUES (%s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (meeting_date, source, ts) DO UPDATE
SET p_cut = EXCLUDED.p_cut, p_hold = EXCLUDED.p_hold, p_hike = EXCLUDED.p_hike,
    retrieved_at = EXCLUDED.retrieved_at
"""


def _window(params: Mapping[str, Any]) -> tuple[dt.date, dt.date] | None:
    """``(from, to)`` for a backfill, ``None`` for a live run."""
    start, end = params.get("from"), params.get("to")
    if start is None and end is None:
        return None
    end = dt.date.fromisoformat(end) if isinstance(end, str) else end
    start = dt.date.fromisoformat(start) if isinstance(start, str) else start
    if end is None:
        end = params["slot"].date()
    if start is None:
        start = end - dt.timedelta(days=MAX_BACKFILL_DAYS)
    if start > end:
        raise ValueError(f"--from {start} is after --to {end}")
    if (end - start).days > MAX_BACKFILL_DAYS:
        raise ValueError(f"backfill window is capped at {MAX_BACKFILL_DAYS} days")
    return start, end


class _Errors:
    """Collects provider errors so one venue failing does not stop the other."""

    def __init__(self) -> None:
        self.transient: ProviderError | None = None
        self.failed: ProviderError | None = None
        self.n_transient = 0
        self.n_failed = 0

    def add(self, err: ProviderError) -> None:
        if err.kind is ErrorKind.TERMS:
            raise err
        if err.kind in (ErrorKind.UNAVAILABLE, ErrorKind.RATE_LIMITED):
            self.n_transient += 1
            self.transient = self.transient or err
        else:
            self.n_failed += 1
            self.failed = self.failed or err

    def raise_if_any(self) -> None:
        if self.transient is not None:
            raise TransientError(
                f"{self.n_transient} venue calls unavailable: {self.transient.message}"
            )
        if self.failed is not None:
            raise RuntimeError(
                f"{self.n_failed} venue calls failed: {self.failed.message}"
            )


def _registered(
    conn: psycopg.Connection, slot: dt.datetime, window: tuple[dt.date, dt.date] | None
) -> list[tuple[int, str, str, str | None, str | None]]:
    """(id, venue, market_id, event, linked_code) of markets still worth reading."""
    floor = (
        dt.datetime.combine(window[0], dt.time.min, tzinfo=dt.UTC) if window else slot
    )
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, venue, market_id, event, linked_code FROM econ.pred_markets"
            " WHERE close_time IS NULL OR close_time >= %s ORDER BY id",
            (floor,),
        )
        return list(cur.fetchall())


def _write_prices(
    conn: psycopg.Connection,
    ids: Mapping[str, int],
    rows: Sequence[Observation],
    ts: dt.datetime,
    run_id: int | None,
    counts: dict[str, int],
) -> None:
    flags: list[tuple[int | None, str, str | None]] = []
    with conn.cursor() as cur:
        for obs in rows:
            pk = ids.get(obs.series)
            if pk is None:
                continue
            if obs.value is None:
                counts["missing"] += 1
                flags.append((None, "missing", f"{obs.source} {obs.series}: no value"))
            cur.execute(UPSERT_PRICE, (pk, ts, obs.value, obs.source, obs.retrieved_at))
            counts["prices"] += 1
    counts["flags"] += record_flags(conn, run_id, flags)


def _poly_class(slug: str) -> str | None:
    if "decrease" in slug:
        return "cut"
    if "no-change" in slug:
        return "hold"
    if "increase" in slug:
        return "hike"
    return None


def _poly_probs(rows: Sequence[Observation]) -> dict[str, Decimal | None]:
    out: dict[str, Decimal | None] = {"cut": None, "hold": None, "hike": None}
    for obs in rows:
        cls = _poly_class(obs.series)
        if cls is None or obs.value is None:
            continue
        out[cls] = (out[cls] or Decimal(0)) + obs.value
    return out


def _kalshi_probs(
    rows: Sequence[Observation], upper: Decimal | None
) -> dict[str, Decimal | None]:
    none: dict[str, Decimal | None] = {"cut": None, "hold": None, "hike": None}
    if upper is None:
        return none
    above: dict[Decimal, Decimal] = {}
    for obs in rows:
        found = _THRESHOLD.search(obs.series)
        if found and obs.value is not None:
            above[Decimal(found.group(1))] = obs.value
    p_hike, p_floor = above.get(upper), above.get(upper - STEP)
    if p_hike is None or p_floor is None or p_floor < p_hike:
        return none
    return {"cut": 1 - p_floor, "hold": p_floor - p_hike, "hike": p_hike}


def _target_upper(conn: psycopg.Connection) -> Decimal | None:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT value FROM econ.observations WHERE series_id LIKE %s"
            " AND value IS NOT NULL ORDER BY obs_date DESC, vintage DESC LIMIT 1",
            ("%DFEDTARU",),
        )
        row = cur.fetchone()
    return row[0] if row else None


def _fomc(
    conn: psycopg.Connection,
    events: Sequence[tuple[str, str]],
    kalshi: Any,
    poly: Any,
    ts: dt.datetime,
    run_id: int | None,
    counts: dict[str, int],
    errors: _Errors,
) -> None:
    upper = _target_upper(conn)
    flags: list[tuple[int | None, str, str | None]] = []
    cuts: dict[str, list[tuple[dt.date, Decimal]]] = {"kalshi": [], "polymarket": []}
    for venue, event in events:
        source = kalshi if venue == "kalshi" else poly
        if source is None:
            continue
        result = source.fomc(event)
        if isinstance(result, Err):
            errors.add(result.error)
            continue
        rows = result.value
        if not rows:
            continue
        probs = _kalshi_probs(rows, upper) if venue == "kalshi" else _poly_probs(rows)
        meeting = max(o.as_of for o in rows)
        retrieved = max(o.retrieved_at for o in rows)
        if venue == "kalshi" and upper is None:
            detail = f"{event}: current target (DFEDTARU) not stored"
            flags.append((None, "missing", detail))
        elif any(v is None for v in probs.values()):
            flags.append((None, "missing", f"{venue} {event}: incomplete outcomes"))
        known = [v for v in probs.values() if v is not None]
        if len(known) == 3 and abs(sum(known, Decimal(0)) - 1) > SUM_TOLERANCE:
            detail = f"{venue} {event}: probabilities sum off 1"
            flags.append((None, "conflict", detail))
        with conn.cursor() as cur:
            cur.execute(
                UPSERT_FOMC,
                (
                    meeting,
                    ts,
                    probs["cut"],
                    probs["hold"],
                    probs["hike"],
                    venue,
                    retrieved,
                ),
            )
        counts["fomc_rows"] += 1
        if probs["cut"] is not None:
            cuts[venue].append((meeting, probs["cut"]))
    for k_date, k_cut in cuts["kalshi"]:
        for p_date, p_cut in cuts["polymarket"]:
            if abs((k_date - p_date).days) <= 3 and abs(k_cut - p_cut) > VENUE_GAP:
                counts["venue_gap"] += 1
                detail = (
                    f"{k_date}: P(cut) kalshi {k_cut:.4f} vs polymarket {p_cut:.4f}"
                )
                flags.append((None, "venue_gap", detail))
    counts["flags"] += record_flags(conn, run_id, flags)


def refresh(
    conn: psycopg.Connection,
    kalshi: Any,
    poly: Any,
    params: Mapping[str, Any],
) -> Mapping[str, int]:
    """Refresh registered markets and FOMC events. ``kalshi``/``poly`` are adapters."""
    slot = params["slot"].astimezone(dt.UTC)
    run_id = params.get("run_id")
    window = _window(params)
    markets = _registered(conn, slot, window)
    counts = {
        "markets": len(markets),
        "prices": 0,
        "missing": 0,
        "fomc_rows": 0,
        "venue_gap": 0,
        "flags": 0,
        "backfill": 1 if window else 0,
    }
    errors = _Errors()
    if window:
        note = "no venue price history: backfill stamps the real slot"
        counts["flags"] += record_flags(conn, run_id, [(None, "missing", note)])
    by_venue: dict[str, dict[str, int]] = {"kalshi": {}, "polymarket": {}}
    for pk, venue, market_id, _event, _code in markets:
        by_venue[venue][market_id] = pk
    if by_venue["kalshi"] and kalshi is not None:
        result = kalshi.prices(list(by_venue["kalshi"]))
        if isinstance(result, Err):
            errors.add(result.error)
        else:
            _write_prices(conn, by_venue["kalshi"], result.value, slot, run_id, counts)
    if by_venue["polymarket"] and poly is not None:
        result = poly.markets("")
        if isinstance(result, Err):
            errors.add(result.error)
        else:
            _write_prices(
                conn, by_venue["polymarket"], result.value, slot, run_id, counts
            )
    events = sorted({(v, e) for _pk, v, _m, e, code in markets if code == "WIRP" and e})
    _fomc(conn, events, kalshi, poly, slot, run_id, counts, errors)
    conn.commit()
    errors.raise_if_any()
    return counts


def _job(params: Mapping[str, Any]) -> Mapping[str, int]:
    """Scheduled entry point. Both adapters are public and need no key."""
    kalshi, poly = KalshiSource(), PolymarketSource()
    try:
        with psycopg.connect(conninfo()) as conn:
            return refresh(conn, kalshi, poly, params)
    finally:
        kalshi.close()
        poly.close()


register(Job(NAME, _job, slot_key(NAME, "minute")))
