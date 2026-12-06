"""Store SEC filings and reported facts in source.filings / source.reported_facts (#83).

Takes any DB-API connection with ``%s`` parameters (psycopg in the worker); the data
package does not import the app. Re-storing the same payload changes nothing: filings
upsert on accession, facts insert-or-skip on their natural key. Every fact keeps its
accession (through filing_id) and its taxonomy and tag.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Any

from platform_data.adapters.sec import PROVIDER_ID, RawFact, Submission, filing_url

_UPSERT_FILING = """
INSERT INTO source.filings (cik, accession, form, filed_date, period_end, url, source,
                            retrieved_at)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (accession) DO UPDATE
SET period_end = COALESCE(EXCLUDED.period_end, source.filings.period_end)
RETURNING id
"""

_INSERT_FACT = """
INSERT INTO source.reported_facts (filing_id, taxonomy, tag, unit, period_start,
    period_end, fiscal_year, fiscal_period, value, source, retrieved_at)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT ON CONSTRAINT uq_reported_facts_key DO NOTHING
"""


def store_submission(conn: Any, sub: Submission, retrieved_at: datetime) -> int:
    """Upsert every filing in a submissions payload. Returns the number of filings."""
    cik = f"{sub.cik:010d}"
    with conn.cursor() as cur:
        for f in sub.filings:
            cur.execute(
                _UPSERT_FILING,
                (cik, f.accession, f.form, f.filed_date, f.period_end,
                 filing_url(sub.cik, f.accession), PROVIDER_ID, retrieved_at),
            )  # fmt: skip
    return len(sub.filings)


def store_companyfacts(
    conn: Any, cik: int, facts: Iterable[RawFact], retrieved_at: datetime
) -> dict[str, int]:
    """Insert facts, creating the filing row for an accession not seen before."""
    filing_ids: dict[str, int] = {}
    inserted = seen = 0
    with conn.cursor() as cur:
        for fact in facts:
            seen += 1
            fid = filing_ids.get(fact.accession)
            if fid is None:
                cur.execute(
                    _UPSERT_FILING,
                    (f"{cik:010d}", fact.accession, fact.form, fact.filed_date, None,
                     filing_url(cik, fact.accession), PROVIDER_ID, retrieved_at),
                )  # fmt: skip
                fid = cur.fetchone()[0]
                filing_ids[fact.accession] = fid
            cur.execute(
                _INSERT_FACT,
                (fid, fact.taxonomy, fact.tag, fact.unit, fact.period_start,
                 fact.period_end, fact.fiscal_year, fact.fiscal_period, fact.value,
                 PROVIDER_ID, retrieved_at),
            )  # fmt: skip
            inserted += cur.rowcount
    return {"facts": seen, "inserted": inserted, "filings": len(filing_ids)}


_INSERT_TX = """
INSERT INTO fin.insider_tx (accession, line, filer_cik, filer_name, issuer_cik, tx_date,
    code, shares, price, acquired_disposed, owned_after, source, retrieved_at)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT ON CONSTRAINT uq_insider_tx_key DO NOTHING
"""


def store_insider_tx(conn: Any, rows: Iterable[Any], retrieved_at: datetime) -> int:
    """Insert Form 4 rows (InsiderTxRow); a rerun inserts nothing. Returns count."""
    added = 0
    with conn.cursor() as cur:
        for r in rows:
            cur.execute(
                _INSERT_TX,
                (r.accession, r.line, r.filer_cik, r.filer_name, r.issuer_cik,
                 r.tx_date,
                 r.code, r.shares, r.price, r.acquired_disposed, r.owned_after,
                 PROVIDER_ID, retrieved_at),
            )  # fmt: skip
            added += cur.rowcount
    return added
