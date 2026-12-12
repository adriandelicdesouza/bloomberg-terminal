"""On-demand loading for one company, when a page asks for data it lacks.

There is no background job for searched companies. A search creates the company,
and each section of its page calls ``ensure`` for its own data the first time that
data is read. The call loads that section for this one company, using the same stage
code the old hydrate job ran, then returns. Sections are independent: a failure is
returned as a reason, and the other sections still load.

Loads are serialised per (company, section), so two requests do not fetch twice.
A section that already has data returns at once.
"""

from __future__ import annotations

import datetime as dt
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from zoneinfo import ZoneInfo

import psycopg

from app.worker import chains, filings, prices
from app.worker.config import conninfo

TZ = ZoneInfo("America/Toronto")
HISTORY_DAYS = 400
SECTIONS = ("prices", "facts", "chain", "ownership")

RETRY_AFTER_S = 600.0
_failed: dict[tuple[int, str], tuple[float, str]] = {}
_NO_FACTS = (
    "NOT EXISTS (SELECT 1 FROM ref.instrument_identifiers x"
    " JOIN source.filings f ON f.cik = lpad(x.value, 10, '0')"
    " JOIN source.reported_facts r ON r.filing_id = f.id"
    " WHERE x.instrument_id = i.id AND x.scheme = 'cik' AND x.valid_to IS NULL)"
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


_locks: dict[tuple[int, str], threading.Lock] = {}
_locks_guard = threading.Lock()


@dataclass(frozen=True)
class Loaded:
    section: str
    ok: bool
    reason: str | None = None


def _lock(instrument_id: int, section: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault((instrument_id, section), threading.Lock())


def _base(instrument_id: int) -> dict[str, Any]:
    now = dt.datetime.now(TZ)
    return {
        "only": [instrument_id],
        "from": (now.date() - dt.timedelta(days=HISTORY_DAYS)).isoformat(),
        "to": now.date().isoformat(),
        "snapshot_ts": now.isoformat(),
    }


def _has_prices(conn: psycopg.Connection, instrument_id: int) -> bool:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT EXISTS (SELECT 1 FROM market.prices_daily"
            " WHERE instrument_id = %s)",
            (instrument_id,),
        )
        return bool(cur.fetchone()[0])


def _has_facts(conn: psycopg.Connection, instrument_id: int) -> bool:
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT NOT {_NO_FACTS} FROM ref.instruments i WHERE i.id = %s",
            (instrument_id,),
        )
        row = cur.fetchone()
        return bool(row and row[0])


def _env() -> dict[str, str]:
    import os

    return dict(os.environ)


def _has_chain(conn: psycopg.Connection, instrument_id: int) -> bool:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT EXISTS (SELECT 1 FROM market.option_chain_snapshots"
            " WHERE underlying_id = %s)",
            (instrument_id,),
        )
        return bool(cur.fetchone()[0])


def _load_prices(conn: psycopg.Connection, instrument_id: int) -> str | None:
    env = _env()
    prices.run_prices_fx(conn, prices.default_sources(), _base(instrument_id), env)
    conn.commit()
    if not _has_prices(conn, instrument_id):
        return "the price source returned no closes for this company"
    return None


def _load_facts(conn: psycopg.Connection, instrument_id: int) -> str | None:
    env = _env()
    if not _has_facts(conn, instrument_id):
        source = filings.sec_source()
        store_ciks(conn, [instrument_id], _sec_tickers(env))
        conn.commit()
        filings.run_filings(
            conn, source, _base(instrument_id), env, dt.datetime.now(dt.UTC)
        )
        conn.commit()
        filings.ingest_facts(conn, source, [instrument_id], dt.datetime.now(dt.UTC))
        conn.commit()
    if not _has_facts(conn, instrument_id):
        return (
            "no SEC facts for this company (not a 10-K/10-Q filer, or no CIK in "
            "SEC's list)"
        )
    return None


def _load_chain(conn: psycopg.Connection, instrument_id: int) -> str | None:
    env = _env()
    with chains._session() as session:
        chains.run_chain_snapshot(
            session, conn, chains.default_sources(), _base(instrument_id), env
        )
    conn.commit()
    if not _has_chain(conn, instrument_id):
        return "no option chain available for this company"
    return None


def _sec_tickers(env: dict[str, str]) -> dict[str, str]:
    from platform_data.adapters.sec import SecProvider

    agent = env.get("SEC_USER_AGENT")
    if not agent:
        raise RuntimeError("SEC_USER_AGENT is not set")
    return SecProvider(user_agent=agent).company_tickers()


def _has_ownership(conn: psycopg.Connection, instrument_id: int) -> bool:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT EXISTS (SELECT 1 FROM fin.insider_tx WHERE instrument_id = %s)"
            " OR EXISTS (SELECT 1 FROM fin.holdings_13f WHERE instrument_id = %s)",
            (instrument_id, instrument_id),
        )
        return bool(cur.fetchone()[0])


def _load_ownership(conn: psycopg.Connection, instrument_id: int) -> str | None:
    from app.worker import ownership

    env = _env()
    store_ciks(conn, [instrument_id], _sec_tickers(env))
    conn.commit()
    ownership.run_ownership(
        conn,
        ownership.sec_source(),
        {"only": [instrument_id]},
        env,
        dt.datetime.now(dt.UTC),
    )
    conn.commit()
    if not _has_ownership(conn, instrument_id):
        return "no Form 4 or 13F rows found for this company (no CIK, or none filed)"
    return None


_LOADERS: dict[str, Callable[[psycopg.Connection, int], str | None]] = {
    "ownership": _load_ownership,
    "prices": _load_prices,
    "facts": _load_facts,
    "chain": _load_chain,
}


def ensure(section: str, instrument_id: int) -> Loaded:
    """Make sure one section has data for this company, loading it now if it does not.

    Returns ``ok`` once the section is present, or the reason it could not be
    loaded. Never raises: a failed load is a reason on the page, not an error on
    the whole search. A failure is remembered for RETRY_AFTER_S, so a page that
    keeps asking does not keep retrying the source.
    """
    if section not in SECTIONS:
        raise ValueError(f"unknown section {section}")
    with _lock(instrument_id, section):
        remembered = _failed.get((instrument_id, section))
        if remembered and time.monotonic() - remembered[0] < RETRY_AFTER_S:
            return Loaded(section, False, remembered[1])
        result = _ensure_once(section, instrument_id)
        if result.ok:
            _failed.pop((instrument_id, section), None)
        elif result.reason:
            _failed[(instrument_id, section)] = (time.monotonic(), result.reason)
        return result


def _ensure_once(section: str, instrument_id: int) -> Loaded:
    try:
        with psycopg.connect(conninfo()) as conn:
            if section == "prices" and _has_prices(conn, instrument_id):
                return Loaded(section, True)
            if section == "facts" and _has_facts(conn, instrument_id):
                return Loaded(section, True)
            if section == "ownership" and _has_ownership(conn, instrument_id):
                return Loaded(section, True)
            if section == "chain" and _has_chain(conn, instrument_id):
                return Loaded(section, True)
            reason = _LOADERS[section](conn, instrument_id)
            return Loaded(section, reason is None, reason)
    except Exception as exc:  # noqa: BLE001 - reported to the page, never raised
        return Loaded(section, False, f"{type(exc).__name__}: {exc}"[:300])
