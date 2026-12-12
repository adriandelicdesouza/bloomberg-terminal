"""Job: ownership ingestion (#606): SEC 13F holders and Form 4 insider transactions.

For each instrument with a stored CIK (``ref.instrument_identifiers``, scheme ``cik``):

- **Form 4**: the issuer's recent Form 4 filings are parsed (``Form4Source``) into
  ``fin.insider_tx`` with ``source='sec_edgar_form4'`` and ``retrieved_at``. An
  ``(accession, line)`` pair is stored once.
- **13F**: the CUSIP is the stored ``cusip`` identifier. Without one, it is derived by
  matching the SEC company name against ``NAMEOFISSUER`` in the 13F data set
  (``find_cusip_by_issuer``: at least 3 lines, one CUSIP holding 80% of them) and stored
  with ``source='sec_13f_name_match'`` so the origin stays visible. A manual CUSIP is
  never replaced. No match means no CUSIP, and the holders panel shows unavailable.
  Holdings come from the data sets named in ``SEC_13F_DATASET_URLS`` (comma separated;
  the SEC names each file by quarter, so the caller names them). Unset: 13F is skipped
  and counted as ``13f_unconfigured``. Nothing is guessed.

Within one data set a filer may report several lines for one CUSIP (different discretion
or sub-managers) and may amend a filing. Lines are summed inside the latest-filed
accession only, so an amendment replaces the original instead of doubling it.

FINRA short interest stays unavailable (D38); this job does not touch it.

Idempotent: inserts use ``ON CONFLICT DO NOTHING`` on the table keys.
"""

from __future__ import annotations

import datetime as dt
import os
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg
from platform_data.provider import ErrorKind, ProviderError

from app.worker import prices
from app.worker.config import conninfo
from app.worker.jobs import Job, TransientError, register, slot_key

NAME = "ownership_refresh"
FORM4_SOURCE = "sec_edgar_form4"
CUSIP_NAME_MATCH = "sec_13f_name_match"
RETRYABLE = {ErrorKind.UNAVAILABLE, ErrorKind.RATE_LIMITED}


def aggregate_13f(rows: Sequence[Any]) -> list[Any]:
    """One row per (filer, period, put_call): sum the lines of the latest accession.

    Rows without shares or value are dropped (the table needs both).
    """
    groups: dict[tuple[str, Any, str | None], list[Any]] = defaultdict(list)
    for r in rows:
        if r.shares is None or r.value is None:
            continue
        groups[(r.filer_cik, r.period, r.put_call)].append(r)
    out: list[Any] = []
    for lines in groups.values():
        latest = max(lines, key=lambda r: (r.filed, r.accession))
        same = [r for r in lines if r.accession == latest.accession]
        shares = sum((r.shares for r in same), Decimal(0))
        value = sum((r.value for r in same), Decimal(0))
        out.append(_replace(latest, shares=shares, value=value))
    return out


def _replace(row: Any, **kw: Any) -> Any:
    import dataclasses

    return dataclasses.replace(row, **kw)


def _identifier(conn: psycopg.Connection, iid: int, scheme: str) -> str | None:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT value FROM ref.instrument_identifiers WHERE instrument_id = %s"
            " AND scheme = %s AND valid_to IS NULL ORDER BY valid_from DESC LIMIT 1",
            (iid, scheme),
        )
        row = cur.fetchone()
    return str(row[0]) if row else None


def _store_cusip(
    conn: psycopg.Connection, iid: int, cusip: str, now: dt.datetime
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO ref.instrument_identifiers (instrument_id, scheme, value,"
            " valid_from, valid_to, source, retrieved_at)"
            " VALUES (%s, 'cusip', %s, %s, NULL, %s, %s)",
            (iid, cusip, now.date(), CUSIP_NAME_MATCH, now),
        )


def insert_insiders(
    conn: psycopg.Connection, iid: int, rows: Sequence[Any], now: dt.datetime
) -> int:
    new = 0
    with conn.cursor() as cur:
        for r in rows:
            cur.execute(
                """
                INSERT INTO fin.insider_tx
                    (accession, line, filer_cik, filer_name, instrument_id, issuer_cik,
                     tx_date, code, shares, price, acquired_disposed, owned_after,
                     source, retrieved_at)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (accession, line) DO NOTHING
                """,
                (
                    r.accession,
                    r.line,
                    r.filer_cik,
                    r.filer_name,
                    iid,
                    r.issuer_cik,
                    r.tx_date,
                    r.code,
                    r.shares,
                    r.price,
                    r.acquired_disposed,
                    r.owned_after,
                    FORM4_SOURCE,
                    now,
                ),
            )
            new += cur.rowcount
    return new


def insert_holdings(
    conn: psycopg.Connection, iid: int, rows: Sequence[Any], now: dt.datetime
) -> int:
    new = 0
    with conn.cursor() as cur:
        for r in aggregate_13f(rows):
            cur.execute(
                """
                INSERT INTO fin.holdings_13f
                    (filer_cik, filer_name, period_end, cusip, instrument_id, put_call,
                     shares, value, currency, source, retrieved_at)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'USD',%s,%s)
                ON CONFLICT ON CONSTRAINT uq_holdings_13f_key DO NOTHING
                """,
                (
                    r.filer_cik,
                    r.filer_name,
                    r.period,
                    r.cusip,
                    iid,
                    r.put_call,
                    r.shares,
                    r.value,
                    r.source,
                    now,
                ),
            )
            new += cur.rowcount
    return new


def _instrument_name(conn: psycopg.Connection, iid: int) -> str | None:
    with conn.cursor() as cur:
        cur.execute("SELECT name FROM ref.instruments WHERE id = %s", (iid,))
        row = cur.fetchone()
    return row[0] if row and row[0] else None


def dataset_urls(env: Mapping[str, str]) -> list[str]:
    raw = env.get("SEC_13F_DATASET_URLS", "")
    return [u.strip() for u in raw.split(",") if u.strip()]


def run_ownership(
    conn: psycopg.Connection,
    sec: Any,
    params: Mapping[str, Any],
    env: Mapping[str, str],
    now: dt.datetime,
    *,
    make_13f: Callable[..., Any] | None = None,
) -> dict[str, int]:
    from platform_data.adapters.sec_13f import Form13FSource
    from platform_data.adapters.sec_form4 import Form4Source

    make_13f = make_13f or Form13FSource
    only = params.get("only")
    universe = (
        prices.universe_of(conn, only) if only else prices.load_universe(conn, env)
    )
    counts = {
        "instruments": len(universe.instruments),
        "no_cik": 0,
        "insiders_new": 0,
        "holdings_new": 0,
        "cusip_resolved": 0,
        "no_cusip": 0,
        "13f_unconfigured": 0,
        "errors": 0,
    }
    urls = dataset_urls(env)
    cache = Path(env["SEC_13F_CACHE_DIR"]) if env.get("SEC_13F_CACHE_DIR") else None
    form4 = Form4Source(sec)
    for iid, _symbol, _ in universe.instruments:
        cik = _identifier(conn, iid, "cik")
        if cik is None:
            counts["no_cik"] += 1
            continue
        try:
            insiders = form4.rows(str(int(cik)))
        except ProviderError as exc:
            if exc.kind in RETRYABLE:
                raise TransientError(str(exc)) from exc
            counts["errors"] += 1
            insiders = []
        counts["insiders_new"] += insert_insiders(conn, iid, insiders, now)
        if not urls:
            counts["13f_unconfigured"] += 1
            conn.commit()
            continue
        cusip = _identifier(conn, iid, "cusip")
        sources = [
            make_13f(
                sec,
                dataset_url=u,
                instrument_cusips={str(iid): cusip} if cusip else {},
                cache_dir=cache,
            )
            for u in urls
        ]
        if cusip is None:
            name = _instrument_name(conn, iid)
            found = sources[0].resolve_cusip(name) if name else None
            if found is None:
                counts["no_cusip"] += 1
                conn.commit()
                continue
            cusip = found[0]
            _store_cusip(conn, iid, cusip, now)
            counts["cusip_resolved"] += 1
            for s in sources:
                s._cusips = {str(iid): cusip}
        for s in sources:
            res = s.holdings_13f(str(iid))
            if hasattr(res, "error"):
                if res.error.kind in RETRYABLE:
                    raise TransientError(str(res.error))
                counts["errors"] += 1
                continue
            counts["holdings_new"] += insert_holdings(conn, iid, res.value, now)
        conn.commit()
    return counts


def sec_source() -> Any:
    from platform_data.adapters.sec import SecProvider

    agent = os.environ.get("SEC_USER_AGENT")
    if not agent:
        raise RuntimeError("SEC_USER_AGENT is not set (configuration, not guessed)")
    return SecProvider(user_agent=agent)


def make_job(
    source_factory: Callable[[], Any] = sec_source,
) -> Callable[[Mapping[str, Any]], dict[str, int]]:
    def fn(params: Mapping[str, Any]) -> dict[str, int]:
        sec = source_factory()
        with psycopg.connect(conninfo()) as conn:
            counts = run_ownership(
                conn, sec, params, dict(os.environ), dt.datetime.now(dt.UTC)
            )
            conn.commit()
        return counts

    return fn


JOB = register(Job(NAME, make_job(), slot_key(NAME, "day")))
