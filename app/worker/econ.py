"""Job: economic series refresh (D20, issue #143, series part).

Refreshes every series registered in ``econ.series`` through the economics facade
(``platform_data.economics.EconSeries``) and upserts each observation into
``econ.observations`` on its natural key ``(series_id, obs_date, vintage)``. Every row
keeps ``source`` and ``retrieved_at``. A date the source reports with no value is stored
with a NULL value, so it shows as unavailable, never as a made-up number.

Vintage: a revisable series (ALFRED) supplies its own vintage date. A non-revisable
series has none, so the row's vintage is the retrieval date (UTC). That convention is
recorded in the run counts (``vintage_from_retrieval``).

Errors follow spec 05: ``unavailable`` and ``rate_limited`` are transient (the run
retries after the other series are written); ``terms`` stops the run at once; any other
error is counted and fails the run without retry. Writes are idempotent, so a rerun
updates rows in place and duplicates nothing.

Prediction markets (Kalshi, Polymarket) and FOMC probabilities are not part of this
module yet (see the issue #143 PR body).
"""

from __future__ import annotations

import datetime as dt
import os
from collections.abc import Mapping, Sequence
from typing import Any
from zoneinfo import ZoneInfo

import psycopg
from platform_data.adapters.boc_valet import BocValetProvider
from platform_data.adapters.fred import FredProvider
from platform_data.economics import EconSeries, SeedRegistry, split_series_id
from platform_data.provider import ErrorKind, Observation, ProviderError
from platform_data.result import Err

from app.worker.config import conninfo
from app.worker.jobs import Job, TransientError, register, slot_key

NAME = "econ_refresh"
TZ = ZoneInfo("America/Toronto")
DEFAULT_LOOKBACK_DAYS = 14

UPSERT = """
INSERT INTO econ.observations
    (series_id, obs_date, value, vintage, source, retrieved_at)
VALUES (%s, %s, %s, %s, %s, %s)
ON CONFLICT (series_id, obs_date, vintage) DO UPDATE
SET value = EXCLUDED.value,
    source = EXCLUDED.source,
    retrieved_at = EXCLUDED.retrieved_at
"""


def _window(params: Mapping[str, Any]) -> tuple[dt.date, dt.date]:
    """[start, end] from --from/--to, defaulting to the last 14 days up to the slot."""
    end = params.get("to")
    end = dt.date.fromisoformat(end) if isinstance(end, str) else end
    if end is None:
        end = params["slot"].astimezone(TZ).date()
    start = params.get("from")
    start = dt.date.fromisoformat(start) if isinstance(start, str) else start
    if start is None:
        start = end - dt.timedelta(days=DEFAULT_LOOKBACK_DAYS)
    if start > end:
        raise ValueError(f"--from {start} is after --to {end}")
    return start, end


def _write(
    conn: psycopg.Connection, series_id: str, rows: Sequence[Observation]
) -> int:
    """Upsert observations for one series. Returns the number of rows written."""
    now = dt.datetime.now(dt.UTC)
    written = 0
    with conn.cursor() as cur:
        for obs in rows:
            # The facade echoes the adapter's native id (e.g. "A191RL1Q225SBEA"); rows
            # are keyed by the full id ("FRED:A191RL1Q225SBEA").
            if obs.series not in (series_id, split_series_id(series_id)[1]):
                raise ValueError(f"facade returned {obs.series!r} for {series_id!r}")
            vintage = obs.vintage or obs.retrieved_at.astimezone(dt.UTC).date()
            cur.execute(
                UPSERT,
                (
                    series_id,
                    obs.as_of,
                    obs.value,
                    vintage,
                    obs.source,
                    obs.retrieved_at or now,
                ),
            )
            written += 1
    return written


def refresh(
    conn: psycopg.Connection,
    econ: Any,
    params: Mapping[str, Any],
) -> Mapping[str, int]:
    """Refresh all registered series in the window. ``econ`` is an EconSeries facade."""
    start, end = _window(params)
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM econ.series ORDER BY id")
        series_ids = [row[0] for row in cur.fetchall()]
    counts = {
        "series": len(series_ids),
        "observations": 0,
        "missing": 0,
        "series_unavailable": 0,
        "series_failed": 0,
        "series_not_served": 0,
        "vintage_from_retrieval": 0,
    }
    transient: ProviderError | None = None
    failed: ProviderError | None = None
    for series_id in series_ids:
        result = econ.observations(series_id, start, end)
        if isinstance(result, Err):
            err: ProviderError = result.error
            if err.kind is ErrorKind.TERMS:
                raise err
            if err.kind is ErrorKind.NOT_FOUND:
                # Rows another job registered (bare DGS10, damodaran) that the
                # facade does not serve. Counted and skipped, not a failure.
                counts["series_not_served"] += 1
                continue
            if err.kind in (ErrorKind.UNAVAILABLE, ErrorKind.RATE_LIMITED):
                counts["series_unavailable"] += 1
                transient = transient or err
            else:
                counts["series_failed"] += 1
                failed = failed or err
            continue
        rows = result.value
        counts["missing"] += sum(1 for o in rows if o.value is None)
        counts["vintage_from_retrieval"] += sum(1 for o in rows if o.vintage is None)
        counts["observations"] += _write(conn, series_id, rows)
        conn.commit()
    if transient is not None:
        raise TransientError(
            f"{counts['series_unavailable']} series unavailable: {transient.message}"
        )
    if failed is not None:
        raise RuntimeError(f"{counts['series_failed']} series failed: {failed.message}")
    return counts


def _job(params: Mapping[str, Any]) -> Mapping[str, int]:
    """Scheduled entry point. Wires the FRED adapter into the economics facade.

    Without FRED_API_KEY it fails loudly, never writing nothing and reporting success.
    """
    key = os.environ.get("FRED_API_KEY")
    if not key:
        raise RuntimeError("econ_refresh: FRED_API_KEY is not set")
    econ = EconSeries(
        SeedRegistry(),
        {"FRED": FredProvider(api_key=key), "BOC": BocValetProvider()},
    )
    with psycopg.connect(conninfo()) as conn:
        counts = refresh(conn, econ, params)
        conn.commit()
    return counts


register(Job(NAME, _job, slot_key(NAME, "day")))
