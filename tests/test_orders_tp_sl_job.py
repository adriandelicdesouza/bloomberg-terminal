"""orders_tp_sl (#148): TP and SL warnings on active orders, including gaps.

Needs PF_TEST_DATABASE_URL. Each test starts from a migrated, empty database.
"""

from __future__ import annotations

import datetime as dt
import os

import psycopg
import pytest

from app.worker import orders_tp_sl
from tests.db_reset import reset_database

DB_URL = os.environ.get("PF_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB_URL, reason="needs PF_TEST_DATABASE_URL")


@pytest.fixture
def conn(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", DB_URL)
    reset_database(DB_URL)
    c = psycopg.connect(DB_URL.replace("postgresql+psycopg://", "postgresql://"))
    yield c
    c.close()


def _seed(
    conn, direction: str, tp: str | None, sl: str | None, closes: list[str]
) -> int:
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO pf.accounts (name, base_currency, is_active)"
            " VALUES ('MAIN', 'USD', true) RETURNING id"
        )
        acct = cur.fetchone()[0]
        cur.execute(
            "INSERT INTO ref.instruments (kind, display_symbol, name, native_currency,"
            " source, retrieved_at)"
            " VALUES ('equity', 'ACME', 'Acme', 'USD', 'test', now())"
            " RETURNING id"
        )
        iid = cur.fetchone()[0]
        for n, close in enumerate(closes):
            cur.execute(
                "INSERT INTO market.prices_daily (instrument_id, trade_date, close,"
                " source, retrieved_at, currency)"
                " VALUES (%s, %s, %s, 'test', now(), 'USD')",
                (iid, dt.date(2026, 12, 1) + dt.timedelta(days=n), close),
            )
        cur.execute(
            "INSERT INTO pf.orders (account_id, instrument_id, direction, take_profit,"
            " stop_loss, level_basis, tp_price, sl_price, status)"
            " VALUES (%s, %s, %s, %s, %s, 'price', %s, %s, 'active') RETURNING id",
            (acct, iid, direction, tp, sl, tp, sl),
        )
        order_id = cur.fetchone()[0]
    conn.commit()
    return order_id


def _status(conn, order_id: int) -> str:
    with conn.cursor() as cur:
        cur.execute("SELECT status FROM pf.orders WHERE id = %s", (order_id,))
        return cur.fetchone()[0]


def _events(conn) -> int:
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM notify.events")
        return cur.fetchone()[0]


def test_long_take_profit_hit_sets_status_and_warns(conn) -> None:
    oid = _seed(conn, "long", "110", "90", ["105", "112"])
    counts = orders_tp_sl.check_orders(conn)
    assert counts["tp_hit"] == 1
    assert _status(conn, oid) == "tp_hit"
    assert _events(conn) == 1


def test_gap_through_the_stop_is_caught(conn) -> None:
    oid = _seed(conn, "long", "120", "95", ["100", "80"])
    orders_tp_sl.check_orders(conn)
    assert _status(conn, oid) == "sl_hit"


def test_short_stop_hit_on_the_way_up(conn) -> None:
    oid = _seed(conn, "short", "80", "105", ["100", "106"])
    orders_tp_sl.check_orders(conn)
    assert _status(conn, oid) == "sl_hit"


def test_no_crossing_keeps_the_order_active(conn) -> None:
    oid = _seed(conn, "long", "110", "90", ["100", "101"])
    counts = orders_tp_sl.check_orders(conn)
    assert counts["ok"] == 1
    assert _status(conn, oid) == "active"
    assert _events(conn) == 0


def test_order_without_a_stored_close_is_unavailable(conn) -> None:
    oid = _seed(conn, "long", "110", "90", [])
    counts = orders_tp_sl.check_orders(conn)
    assert counts["unavailable"] == 1
    assert _status(conn, oid) == "active"
