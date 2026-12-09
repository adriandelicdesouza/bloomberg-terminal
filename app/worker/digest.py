"""Job: daily digest (#150). Reads stored tables, renders via app.notify.digest, stores.

Reads ``pf.nav_daily`` (latest NAV on or before the date), ``notify.events`` (the day's
rule events, Toronto date) and ``source.filings`` (filed that day). Headlines are not
read: no headline source is verified yet, so the digest marks them unavailable. Nothing
is sent. Idempotency key ``digest:YYYY-MM-DD``; a second run for a date that already
has a row is a no-op (``notify.digests.digest_date`` is unique).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping
from typing import Any
from zoneinfo import ZoneInfo

import psycopg

from app.notify.digest import render_digest, store_digest
from app.worker.config import conninfo
from app.worker.jobs import Job, register, slot_key

NAME = "digest"
TZ = ZoneInfo("America/Toronto")


def collect(conn: Any, digest_date: dt.date) -> dict[str, Any]:
    """Read stored inputs for one date as keyword arguments for render_digest."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT as_of_date, nav_usd, day_pnl_usd FROM pf.nav_daily "
            "WHERE as_of_date <= %s ORDER BY as_of_date DESC LIMIT 1",
            (digest_date,),
        )
        nav_row = cur.fetchone()

        cur.execute(
            "SELECT severity, payload FROM notify.events "
            "WHERE (ts AT TIME ZONE 'America/Toronto')::date = %s ORDER BY ts",
            (digest_date,),
        )
        event_rows = cur.fetchall()

        cur.execute(
            "SELECT form, accession, url, source FROM source.filings "
            "WHERE filed_date = %s ORDER BY id",
            (digest_date,),
        )
        filing_rows = cur.fetchall()

    kwargs: dict[str, Any] = {}
    if nav_row is not None:
        kwargs["nav_as_of"], kwargs["nav"], kwargs["pnl"] = (
            nav_row[0],
            nav_row[1],
            nav_row[2],
        )
    kwargs["events"] = [
        {"severity": sev, "text": _event_text(payload)} for sev, payload in event_rows
    ]
    kwargs["filings"] = [
        {"form": form, "title": accession, "source": source, "url": url}
        for form, accession, url, source in filing_rows
    ]
    return kwargs


def _event_text(payload: Any) -> str:
    if isinstance(payload, Mapping):
        return str(payload.get("text") or payload.get("message") or payload)
    return str(payload)


def run_digest(conn: Any, digest_date: dt.date) -> dict[str, int]:
    """Render and store the digest for one date. Sends nothing."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT 1 FROM notify.digests WHERE digest_date = %s", (digest_date,)
        )
        if cur.fetchone() is not None:
            return {"stored": 0, "existing": 1}
    body = render_digest(digest_date, **collect(conn, digest_date))
    store_digest(conn, digest_date, body)
    conn.commit()
    return {"stored": 1, "existing": 0}


def make_job(
    connect: Callable[[], Any] = lambda: psycopg.connect(conninfo()),
) -> Callable[[Mapping[str, Any]], dict[str, int]]:
    def fn(params: Mapping[str, Any]) -> dict[str, int]:
        slot = params["slot"]
        digest_date = slot.astimezone(TZ).date() if slot.tzinfo else slot.date()
        with connect() as conn:
            return run_digest(conn, digest_date)

    return fn


JOB = register(Job(NAME, make_job(), slot_key(NAME, "day")))
