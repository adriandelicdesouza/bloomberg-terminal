"""Job: fill data for tickers the terminal knows but has never loaded (``hydrate_new``).

A ticker opened in the terminal is created as an instrument (instruments/resolve), but
the scheduled jobs only cover holdings, the watchlist and benchmarks, and the chain job
runs once a day. This job runs every few minutes and, for every active equity or ETF
that has no stored price, loads: 400 days of closes (and FX for its currency), its SEC
CIK and filing list, and one option chain snapshot with the fitted surface. Every
equity with no stored XBRL facts gets its SEC companyfacts stored, which the valuation
(annual revenue and operating income), FA and ratios pages read.

Each stage is independent: a failed stage is logged as a ``hydrate_failed`` flag and the
others still run. An instrument that still has no price after a run is not retried for
a day. Nothing is guessed: data a source does not have stays unavailable.
"""

from __future__ import annotations

import datetime as dt
import logging
import os
from collections.abc import Callable, Mapping
from typing import Any
from zoneinfo import ZoneInfo

import psycopg

from app.worker import chains, filings, prices
from app.worker.config import conninfo
from app.worker.jobs import Job, register, slot_key
from app.worker.quality import record_flags

NAME = "hydrate_new"
TZ = ZoneInfo("America/Toronto")
HISTORY_DAYS = 400
MAX_PER_RUN = 5
RETRY_AFTER = "1 day"
log = logging.getLogger("platform.worker.hydrate")


_NO_PRICES = (
    "NOT EXISTS (SELECT 1 FROM market.prices_daily p WHERE p.instrument_id = i.id)"
)
_NO_FACTS = (
    "NOT EXISTS (SELECT 1 FROM ref.instrument_identifiers x"
    " JOIN source.filings f ON f.cik = lpad(x.value, 10, '0')"
    " JOIN source.reported_facts r ON r.filing_id = f.id"
    " WHERE x.instrument_id = i.id AND x.scheme = 'cik' AND x.valid_to IS NULL)"
)


def _cold(conn: psycopg.Connection, limit: int, kinds: str, missing: str) -> list[int]:
    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT i.id FROM ref.instruments i
            WHERE i.is_active AND {kinds} AND {missing}
              AND NOT EXISTS (
                SELECT 1 FROM jobs.data_quality d
                WHERE d.instrument_id = i.id AND d.flag = 'hydrate_failed'
                  AND d.created_at > now() - interval '{RETRY_AFTER}')
            ORDER BY
              EXISTS (SELECT 1 FROM jobs.data_quality q
                      WHERE q.instrument_id = i.id AND q.flag = 'hydrate_requested'
                        AND q.created_at > now() - interval '1 hour') DESC,
              i.id DESC
            LIMIT %s
            """,
            (limit,),
        )
        return [int(r[0]) for r in cur.fetchall()]


def cold_instruments(
    conn: psycopg.Connection, limit: int = MAX_PER_RUN
) -> tuple[list[int], list[int]]:
    """(ids with no stored close, equity ids with no stored XBRL facts).

    Both skip an instrument with a failed attempt in the last day.
    """
    return (
        _cold(conn, limit, "i.kind IN ('equity', 'etf')", _NO_PRICES),
        _cold(conn, limit, "i.kind = 'equity'", _NO_FACTS),
    )


def store_ciks(conn: psycopg.Connection, ids: list[int], tickers: Mapping[str, str]):
    """Store a ``cik`` identifier for equities listed in SEC's ticker file."""
    stored = 0
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, display_symbol FROM ref.instruments
            WHERE id = ANY(%s) AND kind = 'equity' AND NOT EXISTS (
              SELECT 1 FROM ref.instrument_identifiers x
              WHERE x.instrument_id = ref.instruments.id AND x.scheme = 'cik'
                AND x.valid_to IS NULL)
            """,
            (ids,),
        )
        for iid, symbol in cur.fetchall():
            sym = str(symbol).upper()
            cik = tickers.get(sym) or tickers.get(sym.replace(".", "-"))
            if cik is None:
                continue
            now = dt.datetime.now(dt.UTC)
            cur.execute(
                """
                INSERT INTO ref.instrument_identifiers
                    (instrument_id, scheme, value, valid_from, valid_to, source,
                     retrieved_at)
                VALUES (%s, 'cik', %s, %s, NULL, 'sec_edgar', %s)
                """,
                (iid, str(cik), now.date(), now),
            )
            stored += 1
    return stored


def hydrate(
    conn: psycopg.Connection,
    params: Mapping[str, Any],
    env: Mapping[str, str],
    market: Any,
    sec: Callable[[], Any],
    chain_sources: Any,
    tickers: Callable[[], Mapping[str, str]],
) -> dict[str, int]:
    no_prices, no_facts = cold_instruments(conn)
    ids = sorted(set(no_prices) | set(no_facts))
    counts = {
        "instruments": len(ids),
        "prices": 0,
        "filings": 0,
        "facts": 0,
        "surfaces": 0,
    }
    if not ids:
        return counts
    now = dt.datetime.now(TZ)
    run_id = params.get("run_id")
    flags: list[tuple[int | None, str, str | None]] = []
    base = {
        **params,
        "only": no_prices or [0],
        "from": (now.date() - dt.timedelta(days=HISTORY_DAYS)).isoformat(),
        "to": now.date().isoformat(),
        "snapshot_ts": now.isoformat(),
    }

    def stage(name: str, fn: Callable[[], Mapping[str, int]]) -> Mapping[str, int]:
        try:
            out = fn()
            conn.commit()
            return out
        except Exception as exc:  # noqa: BLE001 - a stage failure must not stop others
            conn.rollback()
            log.warning("hydrate stage %s failed: %s", name, exc)
            flags.append((None, "hydrate_failed", f"{name}: {exc}"[:300]))
            return {}

    if no_prices:
        out = stage("prices", lambda: prices.run_prices_fx(conn, market, base, env))
        counts["prices"] = out.get("prices", 0)

    def cik_filings_facts() -> Mapping[str, int]:
        store_ciks(conn, ids, tickers())
        conn.commit()
        source = sec()
        got: dict[str, int] = {}
        if no_prices:
            got = dict(
                filings.run_filings(conn, source, base, env, dt.datetime.now(dt.UTC))
            )
            conn.commit()
        filled, fact_flags = filings.ingest_facts(
            conn, source, no_facts, dt.datetime.now(dt.UTC)
        )
        flags.extend(fact_flags)
        got["facts_filled"] = filled
        return got

    out = stage("filings", cik_filings_facts)
    counts["filings"] = out.get("filings_seen", 0)
    counts["facts"] = out.get("facts_filled", 0)

    def chain() -> Mapping[str, int]:
        with chains._session() as session:
            return chains.run_chain_snapshot(session, conn, chain_sources, base, env)

    if no_prices:
        out = stage("chain", chain)
        counts["surfaces"] = out.get("surfaces", 0)

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT i.id, i.display_symbol FROM ref.instruments i
            WHERE i.id = ANY(%s) AND NOT EXISTS (
              SELECT 1 FROM market.prices_daily p WHERE p.instrument_id = i.id)
            """,
            (no_prices or [0],),
        )
        for iid, symbol in cur.fetchall():
            flags.append((int(iid), "hydrate_failed", f"no prices found for {symbol}"))
        cur.execute(
            f"""
            SELECT i.id, i.display_symbol FROM ref.instruments i
            WHERE i.id = ANY(%s) AND {_NO_FACTS}
            """,
            (no_facts or [0],),
        )
        for iid, symbol in cur.fetchall():
            flags.append((int(iid), "hydrate_failed", f"no SEC facts for {symbol}"))
    record_flags(conn, run_id, flags)
    return counts


def make_job() -> Callable[[Mapping[str, Any]], dict[str, int]]:
    def fn(params: Mapping[str, Any]) -> dict[str, int]:
        env = dict(os.environ)

        def tickers() -> Mapping[str, str]:
            from platform_data.adapters.sec import SecProvider

            agent = env.get("SEC_USER_AGENT")
            if not agent:
                raise RuntimeError("SEC_USER_AGENT is not set")
            return SecProvider(user_agent=agent).company_tickers()

        with psycopg.connect(conninfo()) as conn:
            counts = hydrate(
                conn,
                params,
                env,
                prices.default_sources(),
                filings.sec_source,
                chains.default_sources(),
                tickers,
            )
            conn.commit()
        return counts

    return fn


JOB = register(Job(NAME, make_job(), slot_key(NAME, "minute")))
