"""holdings_check: warnings on open holdings (#149, D21). Warnings only, never trades.

Per open position (net open quantity from pf.lots) the rules in
app/notify/rules/holding.py run as follows:
- expiry: an option expires within OPTION_EXPIRY_WARN_DAYS (default 7).
- concentration: the position's share of the latest NAV is above
  CONCENTRATION_TARGET_PCT (default 10). pf.targets is per group, so one limit
  applies to each holding.
- stale mark: the latest close is older than STALE_MARK_DAYS (default 3).
- fair-value gap: no engine fair value is stored for holdings yet, so it is
  reported as unavailable, never estimated.

A warning is recorded once per (check, account, instrument) while unacknowledged.
A position in a currency other than USD is not valued (no FX here): unavailable.
"""

from __future__ import annotations

import datetime as dt
import os
from collections.abc import Mapping
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import psycopg

from app.notify.core import Event, record_event
from app.notify.rules.holding import (
    concentration_warning,
    expiry_warning,
    stale_mark_warning,
)
from app.worker.config import conninfo
from app.worker.jobs import Job, register, slot_key

NAME = "holdings_check"


def _limits(env: Mapping[str, str]) -> dict[str, Any]:
    return {
        "option_days": int(env.get("OPTION_EXPIRY_WARN_DAYS", "7")),
        "target_pct": env.get("CONCENTRATION_TARGET_PCT", "10"),
        "stale_days": int(env.get("STALE_MARK_DAYS", "3")),
    }


def _positions(conn: psycopg.Connection) -> list[tuple]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT l.account_id, l.instrument_id, i.display_symbol, i.kind, l.currency,
                   SUM(l.open_quantity - l.closed_quantity)::text
            FROM pf.lots l JOIN ref.instruments i ON i.id = l.instrument_id
            WHERE l.direction = 'long' AND l.open_quantity - l.closed_quantity > 0
            GROUP BY l.account_id, l.instrument_id, i.display_symbol, i.kind, l.currency
            ORDER BY l.account_id, i.display_symbol
            """
        )
        return list(cur.fetchall())


def _latest(conn: psycopg.Connection, iid: int) -> tuple[str, dt.date] | None:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT close::text, trade_date FROM market.prices_daily "
            "WHERE instrument_id = %s ORDER BY trade_date DESC LIMIT 1",
            (iid,),
        )
        row = cur.fetchone()
    return None if row is None else (row[0], row[1])


def _nav(conn: psycopg.Connection, account_id: int) -> str | None:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT nav_usd::text FROM pf.nav_daily WHERE account_id = %s "
            "ORDER BY as_of_date DESC LIMIT 1",
            (account_id,),
        )
        row = cur.fetchone()
    return None if row is None else row[0]


def _expiry(conn: psycopg.Connection, iid: int) -> dt.date | None:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT expiry FROM ref.option_contracts WHERE instrument_id = %s", (iid,)
        )
        row = cur.fetchone()
    return None if row is None else row[0]


def _already_open(
    conn: psycopg.Connection, check: str, account_id: int, iid: int
) -> bool:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT 1 FROM notify.events WHERE NOT acknowledged "
            "AND payload->>'check' = %s AND payload->>'account_id' = %s "
            "AND payload->>'instrument_id' = %s LIMIT 1",
            (check, str(account_id), str(iid)),
        )
        return cur.fetchone() is not None


def _emit(conn, env, check, result, account_id, iid, symbol, detail_text) -> bool:
    if result.state != "warning":
        return False
    if _already_open(conn, check, account_id, iid):
        return False
    payload = {
        "title": f"{symbol} {check} warning",
        "text": detail_text,
        "check": check,
        "account_id": account_id,
        "instrument_id": iid,
        "instrument": symbol,
        "detail": {k: str(v) for k, v in (result.detail or {}).items()},
    }
    record_event(
        conn,
        Event(rule_id=None, severity="warning", payload=payload),
        channels=(),
        env=env,
    )
    return True


def run_holding_checks(
    conn: psycopg.Connection, env: Mapping[str, str] | None = None
) -> dict[str, int]:
    env = env if env is not None else os.environ
    lim = _limits(env)
    today = dt.datetime.now(ZoneInfo("America/Toronto")).date()
    counts = {"positions": 0, "warnings": 0, "unavailable": 0}
    for account_id, iid, symbol, _kind, currency, qty in _positions(conn):
        counts["positions"] += 1
        latest = _latest(conn, iid)
        # Stale mark: the date of the latest close.
        if latest is None:
            counts["unavailable"] += 1
        else:
            price, mark_date = latest
            res = stale_mark_warning(mark_date, today, lim["stale_days"])
            counts["warnings"] += _emit(
                conn,
                env,
                "stale_mark",
                res,
                account_id,
                iid,
                symbol,
                f"{symbol} last close is from {mark_date.isoformat()}",
            )
        # Concentration: market value of the position against the latest NAV.
        nav = _nav(conn, account_id)
        if latest is None or nav is None or currency != "USD":
            counts["unavailable"] += 1
        else:
            mv = str(Decimal(price) * Decimal(qty))
            res = concentration_warning(mv, nav, lim["target_pct"])
            counts["warnings"] += _emit(
                conn,
                env,
                "concentration",
                res,
                account_id,
                iid,
                symbol,
                f"{symbol} is above {lim['target_pct']}% of NAV",
            )
        # Expiry: options only.
        expiry = _expiry(conn, iid)
        if expiry is not None:
            res = expiry_warning(expiry, today, lim["option_days"])
            counts["warnings"] += _emit(
                conn,
                env,
                "expiry",
                res,
                account_id,
                iid,
                symbol,
                f"{symbol} expires {expiry.isoformat()}",
            )
        # Fair-value gap: no stored engine fair value yet, so it is unavailable.
        counts["unavailable"] += 1
    conn.commit()
    return counts


def _job(params: Mapping[str, Any]) -> Mapping[str, int]:
    with psycopg.connect(conninfo()) as conn:
        return run_holding_checks(conn)


register(Job(NAME, _job, slot_key(NAME, "day")))
