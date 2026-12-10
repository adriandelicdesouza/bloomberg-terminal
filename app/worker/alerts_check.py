"""alerts_check: threshold rules against the latest stored close (#147).

Each enabled threshold rule takes its target's most recent close from
market.prices_daily. The price is the last close, not a live quote, and the payload
says so. When a rule fires, one event is recorded. While a rule has an
unacknowledged event it records nothing new, so a standing condition does not
re-alert every slot.

Outbound channels are none here: the notify framework's switch (NOTIFY_OUTBOUND_ENABLED)
decides what is sent, and it ships off. Missing data is reported, never invented.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from typing import Any

import psycopg

from app.notify.core import Event, record_event
from app.notify.rules.threshold import evaluate_threshold
from app.worker.config import conninfo
from app.worker.jobs import Job, register, slot_key

NAME = "alerts_check"


def _latest_close(conn: psycopg.Connection, symbol: str) -> tuple[str, dt.date] | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT p.close::text, p.trade_date
            FROM market.prices_daily p
            JOIN ref.instruments i ON i.id = p.instrument_id
            WHERE i.display_symbol = %s AND i.is_active
            ORDER BY p.trade_date DESC
            LIMIT 1
            """,
            (symbol,),
        )
        row = cur.fetchone()
    return None if row is None else (row[0], row[1])


def _open_event(conn: psycopg.Connection, rule_id: int) -> bool:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT 1 FROM notify.events WHERE rule_id = %s AND NOT acknowledged "
            "LIMIT 1",
            (rule_id,),
        )
        return cur.fetchone() is not None


def run_threshold_rules(
    conn: psycopg.Connection, env: Mapping[str, str] | None = None
) -> dict[str, int]:
    counts = {"rules": 0, "fired": 0, "open": 0, "unavailable": 0}
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, target, condition FROM notify.rules "
            "WHERE kind = 'threshold' AND enabled ORDER BY id"
        )
        rules = cur.fetchall()
    for rule_id, target, condition in rules:
        counts["rules"] += 1
        latest = _latest_close(conn, target)
        if latest is None:
            counts["unavailable"] += 1
            continue
        price, as_of = latest
        result = evaluate_threshold(condition, price)
        if result.state == "unavailable":
            counts["unavailable"] += 1
            continue
        if not result.fired:
            continue
        if _open_event(conn, rule_id):
            counts["open"] += 1
            continue
        cond, thr = next(iter(condition.items()))
        payload = {
            "title": f"{target} {cond} {thr}",
            "text": f"{target} last close {price} on {as_of.isoformat()}",
            "instrument": target,
            "price": price,
            "as_of": as_of.isoformat(),
            "condition": condition,
        }
        record_event(
            conn,
            Event(rule_id=rule_id, severity="warning", payload=payload),
            channels=(),
            env=env,
        )
        counts["fired"] += 1
    conn.commit()
    return counts


def _job(params: Mapping[str, Any]) -> Mapping[str, int]:
    with psycopg.connect(conninfo()) as conn:
        return run_threshold_rules(conn)


register(Job(NAME, _job, slot_key(NAME, "minute")))
