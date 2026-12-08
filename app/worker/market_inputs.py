"""Load the market inputs the VAL page needs: FRED DGS10 and Damodaran's implied ERP.

Run on demand: ``python -m app.worker.market_inputs`` inside the worker container. The
scheduled ``econ_refresh`` job is not wired to a provider facade yet (#143), so this
loader stands in for it. It reuses that job's idempotent write, so a rerun updates rows
in place. A date the source reports with no value is stored as NULL, never filled in.

Series: ``DGS10`` (percent) from FRED, and every ``damodaran.erp.*`` series (fractions).
"""

from __future__ import annotations

import datetime as dt
import os
from collections.abc import Sequence

import psycopg
from platform_data.adapters.damodaran import DamodaranSource
from platform_data.adapters.fred import FredProvider
from platform_data.provider import Observation
from platform_data.result import Err

from app.worker import econ
from app.worker.config import conninfo

DGS10_START = dt.date(2016, 1, 1)
UPSERT_SERIES = """
INSERT INTO econ.series
    (id, title, frequency, units, seasonal_adjustment, notes, source, retrieved_at)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (id) DO NOTHING
"""


def _register(
    conn: psycopg.Connection,
    series_id: str,
    title: str,
    frequency: str,
    units: str,
    source: str,
    now: dt.datetime,
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            UPSERT_SERIES,
            (series_id, title, frequency, units, None, title, source, now),
        )


def load_dgs10(conn: psycopg.Connection, fred: FredProvider, today: dt.date) -> int:
    result = fred.observations("DGS10", DGS10_START, today)
    if isinstance(result, Err):
        raise RuntimeError(f"FRED DGS10: {result.error.message}")
    now = dt.datetime.now(dt.UTC)
    _register(
        conn,
        "DGS10",
        "10-Year Treasury Constant Maturity Rate",
        "Daily",
        "Percent",
        "fred",
        now,
    )
    return econ._write(conn, "DGS10", list(result.value))


def load_damodaran_erp(conn: psycopg.Connection, source: DamodaranSource) -> int:
    result = source.erp()
    if isinstance(result, Err):
        raise RuntimeError(f"Damodaran ERP: {result.error.message}")
    by_series: dict[str, list[Observation]] = {}
    for obs in result.value:
        by_series.setdefault(obs.series, []).append(obs)
    now = dt.datetime.now(dt.UTC)
    written = 0
    for series_id, rows in sorted(by_series.items()):
        _register(conn, series_id, series_id, "Annual", "Fraction", "damodaran", now)
        written += econ._write(conn, series_id, rows)
    return written


def main(argv: Sequence[str] | None = None) -> None:
    key = os.environ.get("FRED_API_KEY")
    if not key:
        raise SystemExit("FRED_API_KEY is not set")
    today = dt.datetime.now(dt.UTC).date()
    with psycopg.connect(conninfo()) as conn:
        dgs = load_dgs10(conn, FredProvider(api_key=key), today)
        erp = load_damodaran_erp(conn, DamodaranSource())
        conn.commit()
    print({"dgs10_rows": dgs, "damodaran_erp_rows": erp})


if __name__ == "__main__":
    main()
