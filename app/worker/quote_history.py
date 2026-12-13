"""Job: quote history for traded securities (TRD intraday TP/SL, D52).

Every 15 minutes on market days, one delayed quote from the Yahoo adapter is stored in
``market.quote_history`` for each instrument in ``pf.trades``. This is every security in
PORT, including positions that have since closed, because the ledger does not expose a
per-instrument open flag here. Failed fetches store nothing and are counted as
unavailable. The adapter gives a fetch time but no quote time, so ``quoted_at`` is that
fetch time and the source is ``yahoo:yfinance``. A rerun with the same time is a no-op.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping
from typing import Any

import psycopg

from app.api.market_hours import is_us_extended_open
from app.worker.config import conninfo
from app.worker.jobs import Job, register, slot_key

NAME = "quote_history_record"
FetchFn = Callable[[str], Any]


def _default_fetch(symbol: str) -> Any:
    from platform_data.adapters.yahoo_quote import fetch_quote

    return fetch_quote(symbol)


def universe(conn: psycopg.Connection) -> list[tuple[int, str]]:
    """(instrument_id, Yahoo symbol) for every instrument with a trade in PORT."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT i.id, COALESCE(y.value, i.display_symbol)
            FROM ref.instruments i
            LEFT JOIN ref.instrument_identifiers y
              ON y.instrument_id = i.id AND y.scheme = 'yahoo' AND y.valid_to IS NULL
            WHERE i.id IN (SELECT DISTINCT instrument_id FROM pf.trades)
            ORDER BY i.display_symbol
            """
        )
        return [(int(r[0]), str(r[1])) for r in cur.fetchall()]


def record_quotes(
    conn: psycopg.Connection, fetch: FetchFn = _default_fetch
) -> dict[str, int]:
    from platform_data.adapters.yahoo_quote import SOURCE

    counts = {"securities": 0, "recorded": 0, "unavailable": 0}
    for iid, symbol in universe(conn):
        counts["securities"] += 1
        q = fetch(symbol)
        if q is None or q.last is None or q.last <= 0:
            counts["unavailable"] += 1
            continue
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO market.quote_history
                    (instrument_id, quoted_at, last, bid, ask, source, retrieved_at)
                VALUES (%s, %s, %s, NULL, NULL, %s, %s)
                ON CONFLICT (instrument_id, quoted_at, source) DO NOTHING
                """,
                (iid, q.fetched_at, q.last, SOURCE, dt.datetime.now(dt.UTC)),
            )
            counts["recorded"] += cur.rowcount
    conn.commit()
    return counts


def make_job(fetch: FetchFn = _default_fetch) -> Callable[[Mapping[str, Any]], dict]:
    def _job(params: Mapping[str, Any]) -> dict[str, int]:
        slot = params.get("slot")
        now = slot if isinstance(slot, dt.datetime) else None
        if params.get("if_open", True) and not is_us_extended_open(
            now, inclusive_close=True
        ):
            return {"market_closed": 1}
        with psycopg.connect(conninfo()) as conn:
            return record_quotes(conn, fetch)

    return _job


register(Job(NAME, make_job(), slot_key(NAME, "minute")))
