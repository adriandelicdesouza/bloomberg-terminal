"""Job: SEC filings check for US filers (#139, spec 05 ``filings_check``, D20).

For each universe instrument with a stored CIK (``ref.instrument_identifiers``,
scheme ``cik``), fetch the EDGAR submissions through the domain ``FilingsSource`` and
diff the accession numbers against ``source.filings``. New accessions are inserted
(with ``source`` and ``retrieved_at``, ``instrument_id`` set), and each affected
instrument gets a ``filing_new`` flag on the run, so the nightly revalue
(``revalue_rescore``) picks it up.

Backfill: ``from``/``to`` params (CLI ``--from/--to``) keep only filings whose filed
date is inside the window; ``from`` after ``to`` is rejected. Omitted, nothing is
filtered.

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
from platform_data.industry import sic_division
from platform_data.provider import ErrorKind, Observation, ProviderError
from platform_data.result import Err, Ok, Result

from app.worker import prices
from app.worker.config import conninfo
from app.worker.jobs import Job, TransientError, register, slot_key
from app.worker.quality import record_flags

NAME = "filings_check"
SOURCE = "sec"
ARCHIVE_BASE = "https://www.sec.gov/Archives/edgar/data"
RETRYABLE = {ErrorKind.UNAVAILABLE, ErrorKind.RATE_LIMITED}
HQ_SOURCE = "sec_edgar"  # provider id, as in platform_data.adapters.sec.PROVIDER_ID
US_STATE_OR_TERRITORY_CODES = frozenset(
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT "
    "NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY PR".split()
)


def parse_filing(obs: Observation) -> tuple[str, str, dt.date] | None:
    """``filing:<FORM>:<ACCESSION>`` -> (form, accession, filed date), else None."""
    parts = obs.series.split(":")
    if len(parts) != 3 or parts[0] != "filing" or not parts[2]:
        return None
    return parts[1], parts[2], obs.as_of


def filing_window(
    params: Mapping[str, Any],
) -> tuple[dt.date | None, dt.date | None]:
    """Optional ``[from, to]`` filter on filed date. Both open when omitted."""
    start = dt.date.fromisoformat(params["from"]) if params.get("from") else None
    end = dt.date.fromisoformat(params["to"]) if params.get("to") else None
    if start and end and start > end:
        raise ValueError(f"from {start} is after to {end}")
    return start, end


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


def upsert_hq_sec(
    conn: psycopg.Connection,
    instrument_id: int,
    address: Any,
    as_of: dt.date | None,
    retrieved_at: dt.datetime,
) -> None:
    """Keep exactly one ``hq_sec`` row per instrument, holding the SEC business address.

    Updates the existing row when there is one, inserts otherwise. ``source`` is the SEC
    provider id, ``as_of`` the latest filing date seen, ``retrieved_at`` this run.
    """
    parts = (
        address.street1,
        address.street2,
        address.city,
        " ".join(p for p in (address.state_or_country, address.zip_code) if p) or None,
    )
    line = ", ".join(p for p in parts if p) or None
    cols = (
        line,
        as_of,
        address.street1,
        address.street2,
        address.city,
        address.state_or_country,
        address.state_or_country_description,
        address.zip_code,
        HQ_SOURCE,
        retrieved_at,
    )
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE ref.instrument_locations
            SET address = %s, as_of = %s, street1 = %s, street2 = %s, city = %s,
                state_or_country = %s, state_or_country_description = %s,
                zip_code = %s, source = %s, retrieved_at = %s
            WHERE instrument_id = %s AND kind = 'hq_sec'
            """,
            (*cols, instrument_id),
        )
        if cur.rowcount == 0:
            cur.execute(
                """
                INSERT INTO ref.instrument_locations
                    (instrument_id, kind, address, as_of, street1, street2, city,
                     state_or_country, state_or_country_description, zip_code,
                     source, retrieved_at)
                VALUES (%s, 'hq_sec', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (instrument_id, *cols),
            )


def _fetch_submissions(
    source: Any, cik: str
) -> tuple[Result[Sequence[Observation], ProviderError], Any, str | None]:
    """(filings result, business address or None, SIC code or None). One SEC request.

    The SIC code is the classification the SEC already gives every filer, so it is kept
    from the same response instead of being fetched again.
    """
    if hasattr(source, "submissions_profile"):
        res = source.submissions_profile(cik)
        if isinstance(res, Ok):
            observations, address, sic = res.value
            return Ok(observations), address, sic
        return res, None, None
    if hasattr(source, "submissions_with_address"):
        res = source.submissions_with_address(cik)
        if isinstance(res, Ok):
            observations, address = res.value
            return Ok(observations), address, None
        return res, None, None
    return source.submissions(cik), None, None


def upsert_sec_classification(
    conn: psycopg.Connection, instrument_id: int, sic: str, now: dt.datetime
) -> None:
    """Store the SEC SIC code as the instrument's classification (division and code)."""
    sector = sic_division(sic)
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO ref.instrument_classifications
                (instrument_id, sector, industry, source, retrieved_at)
            VALUES (%s, %s, %s, 'sec:submissions', %s)
            ON CONFLICT (instrument_id) DO UPDATE
            SET sector = EXCLUDED.sector, industry = EXCLUDED.industry,
                source = EXCLUDED.source, retrieved_at = EXCLUDED.retrieved_at
            """,
            (instrument_id, sector, f"SIC {sic}", now),
        )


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
    start, end = filing_window(params)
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
        result, address, sic = _fetch_submissions(source, cik)
        if isinstance(result, Err):
            if result.error.kind in RETRYABLE:
                raise TransientError(str(result.error))
            if result.error.kind is ErrorKind.NOT_FOUND:
                counts["errors"] += 1
                flags.append((iid, "missing", f"no SEC submissions for {symbol}"))
                continue
            raise result.error
        if sic and sic_division(sic) is not None:
            upsert_sec_classification(conn, iid, sic, now)
            counts["sic_classified"] = counts.get("sic_classified", 0) + 1
        filings = [
            f
            for f in (parse_filing(o) for o in result.value)
            if f and (start is None or f[2] >= start) and (end is None or f[2] <= end)
        ]
        counts["filings_seen"] += len(filings)
        if (
            address is not None
            and address.state_or_country in US_STATE_OR_TERRITORY_CODES
        ):
            as_of = max((d for _, _, d in filings), default=None)
            upsert_hq_sec(conn, iid, address, as_of, now)
            counts["hq_sec"] = counts.get("hq_sec", 0) + 1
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
