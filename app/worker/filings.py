"""Job: SEC filings check for US filers (#139, spec 05 ``filings_check``, D20).

For each universe instrument with a stored CIK (``ref.instrument_identifiers``,
scheme ``cik``), fetch the EDGAR submissions through the domain ``FilingsSource`` and
diff the accession numbers against ``source.filings``. New accessions are inserted
(with ``source`` and ``retrieved_at``, ``instrument_id`` set), and each affected
instrument gets a ``filing_new`` flag on the run, so the nightly revalue
(``revalue_rescore``) picks it up.

Idempotency: an accession is inserted once (``ON CONFLICT DO NOTHING``), so a rerun
or a backfill never duplicates a filing. Key ``filings_check:YYYY-MM-DD`` (slot date).

Limits, stated rather than hidden:
- Only filing metadata (form, accession, filed date) is ingested here. XBRL facts are
  not.
- Enqueuing a revalue is recorded as the ``filing_new`` flag; a separate procrastinate
  defer is not wired in this issue.
- Instruments without a stored CIK are skipped and counted as ``no_cik``. No CIK is ever
  guessed.
- The SEC User-Agent comes from ``SEC_USER_AGENT`` (env, never committed). Without it
  the job fails with a configuration error.
"""

from __future__ import annotations

import datetime as dt
import os
from collections.abc import Callable, Mapping, Sequence
from typing import Any

import psycopg
from platform_data.provider import ErrorKind, Observation, ProviderError
from platform_data.result import Err, Result

from app.worker import prices
from app.worker.config import conninfo
from app.worker.jobs import Job, TransientError, register, slot_key
from app.worker.quality import record_flags

NAME = "filings_check"
SOURCE = "sec"
ARCHIVE_BASE = "https://www.sec.gov/Archives/edgar/data"
RETRYABLE = {ErrorKind.UNAVAILABLE, ErrorKind.RATE_LIMITED}


def parse_filing(obs: Observation) -> tuple[str, str, dt.date] | None:
    """``filing:<FORM>:<ACCESSION>`` -> (form, accession, filed date), else None."""
    parts = obs.series.split(":")
    if len(parts) != 3 or parts[0] != "filing" or not parts[2]:
        return None
    return parts[1], parts[2], obs.as_of


def cik_for(conn: psycopg.Connection, instrument_ids: Sequence[int]) -> dict[int, str]:
    if not instrument_ids:
        return {}
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT DISTINCT ON (instrument_id) instrument_id, value
            FROM ref.instrument_identifiers
            WHERE scheme = 'cik' AND instrument_id = ANY(%s)
              AND valid_to IS NULL
            ORDER BY instrument_id, valid_from DESC
            """,
            (list(instrument_ids),),
        )
        return {int(r[0]): str(r[1]) for r in cur.fetchall()}


def insert_new(
    conn: psycopg.Connection,
    instrument_id: int,
    cik: str,
    filings: Sequence[tuple[str, str, dt.date]],
    retrieved_at: dt.datetime,
) -> list[str]:
    """Insert filings not yet stored. Returns the accession numbers that were new."""
    new: list[str] = []
    with conn.cursor() as cur:
        for form, accession, filed in filings:
            cur.execute(
                """
                INSERT INTO source.filings
                    (cik, accession, form, filed_date, url, instrument_id, source,
                     retrieved_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (accession) DO NOTHING
                RETURNING id
                """,
                (
                    f"{int(cik):010d}",
                    accession,
                    form,
                    filed,
                    f"{ARCHIVE_BASE}/{int(cik)}/{accession.replace('-', '')}/",
                    instrument_id,
                    SOURCE,
                    retrieved_at,
                ),
            )
            if cur.fetchone() is not None:
                new.append(accession)
    return new


def ingest_facts(
    conn: psycopg.Connection,
    source: Any,
    ids: Sequence[int],
    now: dt.datetime,
) -> tuple[int, list[tuple[int | None, str, str | None]]]:
    """Store every XBRL fact of each instrument's filer (``fin.reported_facts``).

    Returns ``(instruments filled, flags)``. A filer SEC has no facts for, or a failed
    fetch, becomes a flag; nothing is guessed. Each filer commits on its own.
    """
    from platform_data.provider import ProviderError
    from platform_data.sec_store import store_companyfacts

    flags: list[tuple[int | None, str, str | None]] = []
    filled = 0
    for iid, cik in cik_for(conn, list(ids)).items():
        try:
            cik_int, facts = source.raw_companyfacts(cik)
            store_companyfacts(conn, cik_int, facts, now)
            conn.commit()
            filled += 1
        except ProviderError as exc:
            conn.rollback()
            flags.append((iid, "facts_failed", f"companyfacts {cik}: {exc.message}"))
    return filled, flags


def run_filings(
    conn: psycopg.Connection,
    source: Any,
    params: Mapping[str, Any],
    env: Mapping[str, str],
    now: dt.datetime,
) -> dict[str, int]:
    run_id = params.get("run_id")
    only = params.get("only")
    universe = (
        prices.universe_of(conn, only) if only else prices.load_universe(conn, env)
    )
    ciks = cik_for(conn, [iid for iid, _, _ in universe.instruments])
    counts = {
        "instruments": len(universe.instruments),
        "us_filers": 0,
        "no_cik": 0,
        "filings_new": 0,
        "filings_seen": 0,
        "errors": 0,
    }
    flags: list[tuple[int | None, str, str | None]] = []
    for iid, symbol, _ in universe.instruments:
        cik = ciks.get(iid)
        if cik is None:
            counts["no_cik"] += 1
            continue
        counts["us_filers"] += 1
        result: Result[Sequence[Observation], ProviderError] = source.submissions(cik)
        if isinstance(result, Err):
            if result.error.kind in RETRYABLE:
                raise TransientError(str(result.error))
            if result.error.kind is ErrorKind.NOT_FOUND:
                counts["errors"] += 1
                flags.append((iid, "missing", f"no SEC submissions for {symbol}"))
                continue
            raise result.error
        filings = [f for f in (parse_filing(o) for o in result.value) if f]
        counts["filings_seen"] += len(filings)
        new = insert_new(conn, iid, cik, filings, now)
        if new:
            counts["filings_new"] += len(new)
            flags.append((iid, "filing_new", f"{len(new)} new filing(s) for revalue"))
            if hasattr(source, "raw_companyfacts"):
                filled, fact_flags = ingest_facts(conn, source, [iid], now)
                counts["facts_filled"] = counts.get("facts_filled", 0) + filled
                flags.extend(fact_flags)
    counts["flags"] = record_flags(conn, run_id, flags)
    return counts


def sec_source() -> Any:
    from platform_data.adapters.sec import SecProvider

    agent = os.environ.get("SEC_USER_AGENT")
    if not agent:
        raise RuntimeError("SEC_USER_AGENT is not set (configuration, not guessed)")
    return SecProvider(user_agent=agent)


def make_job(
    source_factory: Callable[[], Any] = sec_source,
    env: Mapping[str, str] | None = None,
) -> Callable[[Mapping[str, Any]], dict[str, int]]:
    def fn(params: Mapping[str, Any]) -> dict[str, int]:
        cfg = dict(os.environ) if env is None else dict(env)
        source = source_factory()
        now = dt.datetime.now(dt.UTC)
        with psycopg.connect(conninfo()) as conn:
            counts = run_filings(conn, source, params, cfg, now)
            conn.commit()
        return counts

    return fn


JOB = register(Job(NAME, make_job(), slot_key(NAME, "day")))
