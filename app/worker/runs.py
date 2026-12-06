"""jobs.definitions and jobs.runs bookkeeping (spec 05: idempotent, history per run).

A run is keyed by its idempotency key. Starting a run whose key already succeeded is a
no-op; a key whose earlier attempt failed is reused (the row is updated), so retries
and reruns never duplicate rows.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

import psycopg

from app.worker.config import JobSchedule


def upsert_definitions(
    conn: psycopg.Connection, jobs: Mapping[str, JobSchedule]
) -> None:
    with conn.cursor() as cur:
        for job in jobs.values():
            cur.execute(
                """
                INSERT INTO jobs.definitions (name, schedule, enabled, description)
                VALUES (%s, %s, true, %s)
                ON CONFLICT (name) DO UPDATE
                SET schedule = EXCLUDED.schedule, description = EXCLUDED.description
                """,
                (job.name, job.cron, job.description),
            )


def start_run(
    conn: psycopg.Connection, definition: str, key: str, parameters: Mapping[str, Any]
) -> int | None:
    """Mark a run as running. None when the key already succeeded (skip)."""
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO jobs.runs (definition, status, idempotency_key, parameters)
            VALUES (%s, 'running', %s, %s::jsonb)
            ON CONFLICT (idempotency_key) DO UPDATE
            SET status = 'running', started_at = now(), finished_at = NULL, error = NULL
            WHERE jobs.runs.status <> 'succeeded'
            RETURNING id
            """,
            (definition, key, json.dumps(dict(parameters), default=str)),
        )
        row = cur.fetchone()
    return int(row[0]) if row else None


def finish_run(
    conn: psycopg.Connection,
    run_id: int,
    status: str,
    *,
    counts: Mapping[str, int] | None = None,
    error: str | None = None,
    log_excerpt: str | None = None,
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE jobs.runs
            SET status = %s, finished_at = now(), counts = %s::jsonb, error = %s,
                log_excerpt = %s
            WHERE id = %s
            """,
            (status, json.dumps(dict(counts or {})), error, log_excerpt, run_id),
        )


def last_success_key(conn: psycopg.Connection, definition: str, key: str) -> bool:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT 1 FROM jobs.runs "
            "WHERE idempotency_key = %s AND status = 'succeeded'",
            (key,),
        )
        return cur.fetchone() is not None
