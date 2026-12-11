"""TP/SL paper close against Postgres (TRD, D52).

Needs PF_TEST_DATABASE_URL (a disposable Postgres 17 database). Each test starts from a
migrated, empty database.
"""

from __future__ import annotations

import datetime as dt
import os

import psycopg
import pytest

from app.api.deps import make_session_factory
from app.api.valuation.tp_sl import check_active_orders
from tests.db_reset import reset_database

DB_URL = os.environ.get("PF_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB_URL, reason="needs PF_TEST_DATABASE_URL")


@pytest.fixture
def conn():
    reset_database(DB_URL)
    c = psycopg.connect(DB_URL.replace("postgresql+psycopg://", "postgresql://"))
    yield c
    c.close()


def _seed_long_position(conn, tp: str | None, sl: str | None) -> dict[str, int]:
    """One USD long lot of 10 bought at 100, one active order with the given levels."""
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO pf.accounts (name, base_currency, is_active)"
            " VALUES ('MAIN', 'USD', true) RETURNING id"
        )
        acct = cur.fetchone()[0]
        cur.execute(
            "INSERT INTO ref.instruments (kind, display_symbol, name, native_currency,"
            " source, retrieved_at)"
            " VALUES ('equity', 'ACME', 'Acme', 'USD', 'test', now()) RETURNING id"
        )
        iid = cur.fetchone()[0]
        cur.execute(
            "INSERT INTO pf.trades (account_id, instrument_id, side, quantity, price,"
            " currency, fees, trade_date) VALUES (%s, %s, 'buy', 10, 100, 'USD', 0,"
            " '2026-12-01') RETURNING id",
            (acct, iid),
        )
        trade_id = cur.fetchone()[0]
        cur.execute(
            "INSERT INTO pf.lots (account_id, instrument_id, direction,"
            " opening_trade_id, opened_at, open_quantity, closed_quantity, currency,"
            " cost_per_unit, cost_per_unit_usd)"
            " VALUES (%s, %s, 'long', %s, now(), 10, 0, 'USD', 100, 100)"
            " RETURNING id",
            (acct, iid, trade_id),
        )
        lot_id = cur.fetchone()[0]
        cur.execute(
            "INSERT INTO pf.orders (account_id, instrument_id, lot_id, direction,"
            " take_profit, stop_loss, level_basis, tp_price, sl_price, status)"
            " VALUES (%s, %s, %s, 'long', %s, %s, 'price', %s, %s, 'active')"
            " RETURNING id",
            (acct, iid, lot_id, tp, sl, tp, sl),
        )
        order_id = cur.fetchone()[0]
    conn.commit()
    return {"instrument": iid, "lot": lot_id, "order": order_id}


def _quote(conn, iid: int, when: dt.datetime, last: str) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO market.quote_history (instrument_id, quoted_at, last, source)"
            " VALUES (%s, %s, %s, 'yahoo:yfinance')",
            (iid, when, last),
        )
    conn.commit()


def _count(conn, sql: str, args=()) -> int:
    with conn.cursor() as cur:
        cur.execute(sql, args)
        return cur.fetchone()[0]


def _run(url: str) -> dict[str, int]:
    factory = make_session_factory(url)
    with factory() as session:
        return check_active_orders(session)


def test_a_hit_closes_once_and_writes_one_integrity_row(conn):
    seeded = _seed_long_position(conn, tp="105", sl="95")
    with conn.cursor() as cur:
        cur.execute(
            "SELECT created_at FROM pf.orders WHERE id = %s", (seeded["order"],)
        )
        created = cur.fetchone()[0]
    _quote(conn, seeded["instrument"], created + dt.timedelta(minutes=5), "103.00")
    _quote(conn, seeded["instrument"], created + dt.timedelta(minutes=10), "105.50")
    _quote(conn, seeded["instrument"], created + dt.timedelta(minutes=15), "90.00")

    counts = _run(DB_URL)
    assert counts["tp_hit"] == 1

    # Idempotent: a second run closes nothing again.
    again = _run(DB_URL)
    assert again["tp_hit"] == 0
    assert again["orders"] == 0

    with conn.cursor() as cur:
        cur.execute("SELECT status FROM pf.orders WHERE id = %s", (seeded["order"],))
        assert cur.fetchone()[0] == "tp_hit"
    closes = _count(
        conn, "SELECT count(*) FROM pf.trades WHERE close_lot_id = %s", (seeded["lot"],)
    )
    assert closes == 1
    with conn.cursor() as cur:
        cur.execute(
            "SELECT side, quantity::text, price::text FROM pf.trades"
            " WHERE close_lot_id = %s",
            (seeded["lot"],),
        )
        assert cur.fetchone() == ("sell", "10.00000000", "105.00000000")
    rows = _count(
        conn,
        "SELECT count(*) FROM pf.integrity_log"
        " WHERE action = 'tp_hit' AND entity_id = %s",
        (seeded["order"],),
    )
    assert rows == 1


def test_quotes_before_booking_do_not_trigger(conn):
    seeded = _seed_long_position(conn, tp="105", sl=None)
    with conn.cursor() as cur:
        cur.execute(
            "SELECT created_at FROM pf.orders WHERE id = %s", (seeded["order"],)
        )
        created = cur.fetchone()[0]
    _quote(conn, seeded["instrument"], created - dt.timedelta(hours=1), "120.00")
    counts = _run(DB_URL)
    assert counts["tp_hit"] == 0
    assert _count(conn, "SELECT count(*) FROM pf.integrity_log") == 0


def test_a_daily_close_past_the_level_alone_does_not_close(conn):
    """Intraday quotes are the only source for TP/SL (TRD, Decided).

    The retired daily check fired on a stored daily close. A daily close past the TP,
    with no intraday quote recorded after booking, must not close the trade, book a
    sell, write an integrity row or change the order status.
    """
    seeded = _seed_long_position(conn, tp="105", sl="95")
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO market.prices_daily (instrument_id, trade_date, close,"
            " source, retrieved_at, currency)"
            " VALUES (%s, '2026-12-10', '120.00', 'test', now(), 'USD')",
            (seeded["instrument"],),
        )
    conn.commit()

    counts = _run(DB_URL)
    assert counts["tp_hit"] == 0
    assert counts["no_hit"] == 1
    with conn.cursor() as cur:
        cur.execute("SELECT status FROM pf.orders WHERE id = %s", (seeded["order"],))
        assert cur.fetchone()[0] == "active"
    assert (
        _count(conn, "SELECT count(*) FROM pf.trades WHERE close_lot_id IS NOT NULL")
        == 0
    )
    assert _count(conn, "SELECT count(*) FROM pf.integrity_log") == 0
