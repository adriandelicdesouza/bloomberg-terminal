"""Job: sector and industry for held instruments (``classify_holdings``).

Universe: every active instrument with a trade in ``pf.trades``, with its Yahoo symbol
(the ``yahoo`` identifier, else the display symbol), as the prices job resolves them.
Each is looked up once per run through the yfinance adapter (unofficial, delayed, D32).

Writes are upserts on ``ref.instrument_classifications``: one row per instrument with
``source`` and ``retrieved_at``. A blank value from Yahoo is stored as NULL, never
guessed. ``not_found`` leaves the existing row alone and is counted as a gap. A provider
outage (unavailable or rate limited) raises ``TransientError`` so the run is retried.

Sources are injected (``make_job``); the registered job uses the yfinance adapter.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping, Sequence
from typing import Any

import psycopg
from platform_data.adapters.yf import Classification
from platform_data.industry import sic_division
from platform_data.provider import ErrorKind, ProviderError
from platform_data.result import Err

from app.worker.config import conninfo
from app.worker.jobs import Job, TransientError, register, slot_key

NAME = "classify_holdings"
RETRYABLE = {ErrorKind.UNAVAILABLE, ErrorKind.RATE_LIMITED}


def default_source() -> Any:
    from platform_data.adapters.yf import YFinanceSource

    return YFinanceSource()


FRESH_DAYS = 90


def load_universe(conn: psycopg.Connection) -> list[tuple[int, str]]:
    """``(instrument_id, yahoo symbol)`` for each active instrument with a trade."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT i.id, COALESCE(y.value, i.display_symbol)
            FROM ref.instruments i
            LEFT JOIN ref.instrument_identifiers y
              ON y.instrument_id = i.id AND y.scheme = 'yahoo' AND y.valid_to IS NULL
            WHERE i.is_active
              AND i.id IN (SELECT DISTINCT instrument_id FROM pf.trades)
              -- Fetch only what is missing or older than FRESH_DAYS. A SEC SIC code
              -- Fetch only what is missing or older than FRESH_DAYS. A SEC SIC code
              -- (written by the filings job from data it already fetched) counts.
                SELECT 1 FROM ref.instrument_classifications c
                WHERE c.instrument_id = i.id
                  AND c.retrieved_at > now() - make_interval(days => %s))
            ORDER BY i.display_symbol
            """,
            (FRESH_DAYS,),
        )
        return [(int(r[0]), str(r[1])) for r in cur.fetchall()]


def upsert_classifications(
    conn: psycopg.Connection, rows: Sequence[tuple[int, Classification]]
) -> int:
    data = [(iid, c.sector, c.industry, c.source, c.retrieved_at) for iid, c in rows]
    if not data:
        return 0
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO ref.instrument_classifications
                (instrument_id, sector, industry, source, retrieved_at)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (instrument_id) DO UPDATE
            SET sector = EXCLUDED.sector, industry = EXCLUDED.industry,
                source = EXCLUDED.source, retrieved_at = EXCLUDED.retrieved_at
            """,
            data,
        )
    return len(data)


def load_sec_universe(conn: psycopg.Connection) -> list[tuple[int, str]]:
    """``(instrument_id, CIK)``: active equities with a CIK and no fresh SEC SIC code.

    Covers every equity, not only held or watched ones."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT i.id, k.value
            FROM ref.instruments i
            JOIN ref.instrument_identifiers k
              ON k.instrument_id = i.id AND k.scheme = 'cik' AND k.valid_to IS NULL
            WHERE i.is_active AND i.kind = 'equity'
              AND NOT EXISTS (
                SELECT 1 FROM ref.instrument_classifications c
                WHERE c.instrument_id = i.id AND c.source = 'sec:submissions'
                  AND c.retrieved_at > now() - make_interval(days => %s))
            ORDER BY i.display_symbol
            """,
            (FRESH_DAYS,),
        )
        return [(int(r[0]), str(r[1])) for r in cur.fetchall()]


def sec_sic_pass(
    conn: psycopg.Connection, sec: Any, now: dt.datetime
) -> dict[str, int]:
    """Store the SEC SIC code for each equity without a fresh one.

    One SEC submissions request per company. No SIC code means counted, not guessed.
    """
    from app.worker.filings import upsert_sec_classification

    counts = {"sec_classified": 0, "sec_no_sic": 0, "sec_not_found": 0}
    for iid, cik in load_sec_universe(conn):
        result = sec.submissions_profile(cik)
        if isinstance(result, Err):
            error: ProviderError = result.error
            if error.kind is ErrorKind.NOT_FOUND:
                counts["sec_not_found"] += 1
                continue
            if error.kind in RETRYABLE:
                raise TransientError(str(error))
            raise error
        _observations, _address, sic = result.value
        if sic and sic_division(sic) is not None:
            upsert_sec_classification(conn, iid, sic, now)
            counts["sec_classified"] += 1
        else:
            counts["sec_no_sic"] += 1
    return counts


def run_classify(
    conn: psycopg.Connection,
    source: Any,
    params: Mapping[str, Any],
    sec: Any = None,
    now: dt.datetime | None = None,
) -> dict[str, int]:
    """The job body. ``conn`` is the job's own connection; the caller commits.

    SEC SIC codes first (every active equity with a CIK), then the yfinance profile for
    held instruments still without a fresh classification.
    """
    counts: dict[str, int] = {}
    if sec is not None:
        counts.update(sec_sic_pass(conn, sec, now or dt.datetime.now(dt.UTC)))
    universe = load_universe(conn)
    rows: list[tuple[int, Classification]] = []
    counts.update({"classified": 0, "not_found": 0})
    for iid, symbol in universe:
        result = source.classification(symbol)
        if isinstance(result, Err):
            error: ProviderError = result.error
            if error.kind is ErrorKind.NOT_FOUND:
                counts["not_found"] += 1
                continue
            if error.kind in RETRYABLE:
                raise TransientError(str(error))
            raise error
        rows.append((iid, result.value))
    counts["classified"] = upsert_classifications(conn, rows)
    return counts


def make_job(
    source_factory: Callable[[], Any] = default_source,
) -> Callable[[Mapping[str, Any]], dict[str, int]]:
    def fn(params: Mapping[str, Any]) -> dict[str, int]:
        source = source_factory()
        from app.worker.filings import sec_source

        sec = sec_source()
        with psycopg.connect(conninfo()) as conn:
            counts = run_classify(conn, source, params, sec=sec)
            conn.commit()
        return counts

    return fn


JOB = register(Job(NAME, make_job(), slot_key(NAME, "day")))

__all__ = ["JOB", "NAME", "run_classify", "upsert_classifications", "make_job"]
