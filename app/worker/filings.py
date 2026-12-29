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


def _prior_with_sections(
    conn: psycopg.Connection, cik: str, filing_id: int, family: str
) -> int | None:
    """Latest earlier filing of the same form family that has stored sections."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT p.id
            FROM source.filings c
            JOIN source.filings p
              ON p.cik = c.cik AND p.id <> c.id
             AND replace(p.form, '/A', '') = %s
             AND (p.filed_date, p.id) < (c.filed_date, c.id)
            WHERE c.id = %s AND c.cik = %s
              AND EXISTS (SELECT 1 FROM source.filing_sections s
                          WHERE s.filing_id = p.id)
            ORDER BY p.filed_date DESC, p.id DESC
            LIMIT 1
            """,
            (family, filing_id, cik),
        )
        row = cur.fetchone()
    return int(row[0]) if row else None


def store_sections_and_diffs(
    conn: psycopg.Connection,
    filing_id: int,
    cik: str,
    family: str,
    sections: Mapping[str, list[str]],
    sha256: str,
    archive_path: str | None,
    now: dt.datetime,
) -> tuple[int, int]:
    """Insert the extracted sections and their diffs against the prior filing.

    Returns ``(sections stored, diffs stored)``. Reruns insert nothing twice.
    """
    from platform_data.sec_sections import diff_paragraphs
    from psycopg.types.json import Jsonb

    stored = diffs = 0
    prior = _prior_with_sections(conn, cik, filing_id, family)
    with conn.cursor() as cur:
        for name, paragraphs in sections.items():
            cur.execute(
                """
                INSERT INTO source.filing_sections
                    (filing_id, section, paragraphs, paragraph_count, content_sha256,
                     archive_path, source, retrieved_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (filing_id, section) DO NOTHING
                """,
                (
                    filing_id,
                    name,
                    Jsonb(paragraphs),
                    len(paragraphs),
                    sha256,
                    archive_path,
                    SOURCE,
                    now,
                ),
            )
            stored += cur.rowcount
            if prior is None:
                continue
            cur.execute(
                "SELECT paragraphs FROM source.filing_sections "
                "WHERE filing_id = %s AND section = %s",
                (prior, name),
            )
            old = cur.fetchone()
            if old is None:
                continue
            d = diff_paragraphs(list(old[0]), paragraphs)
            cur.execute(
                """
                INSERT INTO source.filing_section_diffs
                    (filing_id, prior_filing_id, section, added, removed, hunks,
                     added_count, removed_count, unchanged_count, source, retrieved_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (filing_id, prior_filing_id, section) DO NOTHING
                """,
                (
                    filing_id,
                    prior,
                    name,
                    Jsonb(d["added"]),
                    Jsonb(d["removed"]),
                    Jsonb(d["hunks"]),
                    d["added_count"],
                    d["removed_count"],
                    d["unchanged_count"],
                    SOURCE,
                    now,
                ),
            )
            diffs += cur.rowcount
    return stored, diffs


def ingest_sections(
    conn: psycopg.Connection,
    source: Any,
    iid: int,
    cik: str,
    new: Sequence[str],
    now: dt.datetime,
) -> tuple[dict[str, int], list[tuple[int | None, str, str | None]]]:
    """Store ``primary_document`` and, for new 10-K/10-Q filings, sections and diffs.

    Degrades gracefully: a source without the capability, a filing without a primary
    document, or a failed download is skipped (a failed one is flagged), and the filing
    row itself is never affected. Each filing commits on its own.
    """
    from platform_data.sec_sections import extract_sections, form_family

    counts = {"sections_stored": 0, "diffs_stored": 0}
    flags: list[tuple[int | None, str, str | None]] = []
    if not (
        hasattr(source, "submissions_detail")
        and hasattr(source, "fetch_filing_document")
    ):
        return counts, flags
    detail = source.submissions_detail(cik)
    if isinstance(detail, Err):
        flags.append((iid, "sections_failed", f"submissions {cik}: {detail.error}"))
        return counts, flags
    docs = {f.accession: f.primary_document for f in detail.value.filings}
    with conn.cursor() as cur:
        cur.executemany(
            "UPDATE source.filings SET primary_document = %s "
            "WHERE accession = %s AND cik = %s AND primary_document IS NULL",
            [(d, a, f"{int(cik):010d}") for a, d in docs.items() if d],
        )
    conn.commit()
    rows: list[tuple[int, str, str, dt.date]] = []
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, accession, form, filed_date FROM source.filings "
            "WHERE accession = ANY(%s) ORDER BY filed_date, id",
            (list(new),),
        )
        rows = [(int(r[0]), r[1], r[2], r[3]) for r in cur.fetchall()]
    for filing_id, accession, form, _ in rows:
        family = form_family(form)
        document = docs.get(accession)
        if family is None or not document:
            continue
        try:
            fetched = source.fetch_filing_document(cik, accession, document)
            sections = extract_sections(fetched.content, form)
            if sections:
                s, d = store_sections_and_diffs(
                    conn,
                    filing_id,
                    f"{int(cik):010d}",
                    family,
                    sections,
                    fetched.sha256,
                    fetched.raw_ref,
                    now,
                )
                counts["sections_stored"] += s
                counts["diffs_stored"] += d
            conn.commit()
        except ProviderError as exc:
            conn.rollback()
            flags.append((iid, "sections_failed", f"{accession}: {exc.message}"))
    return counts, flags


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
            sec_counts, sec_flags = ingest_sections(conn, source, iid, cik, new, now)
            for key, n in sec_counts.items():
                counts[key] = counts.get(key, 0) + n
            flags.extend(sec_flags)
    counts["flags"] = record_flags(conn, run_id, flags)
    return counts


def sec_source() -> Any:
    from pathlib import Path

    from platform_data.adapters.sec import SecProvider
    from platform_data.archive import RawArchive

    agent = os.environ.get("SEC_USER_AGENT")
    if not agent:
        raise RuntimeError("SEC_USER_AGENT is not set (configuration, not guessed)")
    archive_dir = os.environ.get("PLATFORM_ARCHIVE_DIR", "").strip()
    archive = RawArchive(Path(archive_dir)) if archive_dir else None
    return SecProvider(user_agent=agent, archive=archive)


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
