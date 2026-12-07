"""Data-quality flags for a job run (spec 05, table ``jobs.data_quality``).

Flags are written per run, per instrument where one applies, so the page can show them
next to the run. A flag is never dropped silently.
"""

from __future__ import annotations

from collections.abc import Iterable

import psycopg


def record_flags(
    conn: psycopg.Connection,
    run_id: int | None,
    rows: Iterable[tuple[int | None, str, str | None]],
) -> int:
    """Insert ``(instrument_id, flag, detail)`` rows; return the count."""
    if run_id is None:
        return 0
    items = [(run_id, iid, flag, detail) for iid, flag, detail in rows]
    if not items:
        return 0
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO jobs.data_quality (run_id, instrument_id, flag, detail)
            VALUES (%s, %s, %s, %s)
            """,
            items,
        )
    return len(items)
