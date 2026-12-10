"""orders_tp_sl: take-profit and stop-loss warnings on active orders (#148, D21).

Each active order is checked against the latest stored close, and the close before it
(prev_mark), so a level crossed in a gap is still caught. A hit sets the order's status
and records one warning event. Warnings only: nothing is traded or executed here.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from typing import Any

import psycopg

from app.notify.core import Event, record_event
from app.notify.rules.tp_sl import evaluate_tp_sl
from app.worker.config import conninfo
from app.worker.jobs import Job, register, slot_key

NAME = "orders_tp_sl"
STATUS = {"tp": "tp_hit", "sl": "sl_hit"}


def _last_two_closes(
    conn: psycopg.Connection, instrument_id: int
) -> list[tuple[str, dt.date]]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT close::text, trade_date FROM market.prices_daily "
            "WHERE instrument_id = %s ORDER BY trade_date DESC LIMIT 2",
            (instrument_id,),
        )
        return list(cur.fetchall())


def check_orders(
    conn: psycopg.Connection, env: Mapping[str, str] | None = None
) -> dict[str, int]:
    counts = {"orders": 0, "tp_hit": 0, "sl_hit": 0, "ok": 0, "unavailable": 0}
    with conn.cursor() as cur:
        cur.execute(
            "SELECT o.id, o.instrument_id, o.direction, o.tp_price::text, "
            "o.sl_price::text, i.display_symbol FROM pf.orders o "
            "JOIN ref.instruments i ON i.id = o.instrument_id "
            "WHERE o.status = 'active' ORDER BY o.id"
        )
        orders = cur.fetchall()
    for order_id, iid, direction, tp, sl, symbol in orders:
        counts["orders"] += 1
        closes = _last_two_closes(conn, iid)
        if not closes:
            counts["unavailable"] += 1
            continue
        mark, as_of = closes[0]
        prev = closes[1][0] if len(closes) > 1 else None
        result = evaluate_tp_sl(direction, tp, sl, mark, prev)
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE pf.orders SET last_checked_at = now() WHERE id = %s",
                (order_id,),
            )
        if result.state == "unavailable":
            counts["unavailable"] += 1
            continue
        if not result.fired:
            counts["ok"] += 1
            continue
        level = result.detail["level"]
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE pf.orders SET status = %s WHERE id = %s AND status = 'active'",
                (STATUS[level], order_id),
            )
        payload = {
            "title": f"{symbol} {level.upper()} hit",
            "text": (
                f"{symbol} {direction} order {order_id}: {level.upper()} level "
                f"{result.detail['level_price']} crossed; last close {mark} "
                f"on {as_of.isoformat()}"
            ),
            "order_id": order_id,
            "instrument": symbol,
            "level": level,
            "mark": mark,
            "as_of": as_of.isoformat(),
        }
        record_event(
            conn,
            Event(rule_id=None, severity="warning", payload=payload),
            channels=(),
            env=env,
        )
        counts[STATUS[level]] += 1
    conn.commit()
    return counts


def _job(params: Mapping[str, Any]) -> Mapping[str, int]:
    with psycopg.connect(conninfo()) as conn:
        return check_orders(conn)


register(Job(NAME, _job, slot_key(NAME, "day")))
