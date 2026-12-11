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


def _seed(
    conn,
    *,
    direction: str = "long",
    currency: str = "USD",
    fx: str | None = None,
    fx_source: str | None = None,
    with_lot: bool = True,
    tp: str | None,
    sl: str | None,
) -> dict[str, int]:
    """One account, instrument, buy (or sell_short) trade, lot and active order.

    ``direction`` is the order and lot direction. A short lot is opened by a
    ``sell_short`` trade. ``with_lot=False`` seeds the order with no lot at all.
    """
    is_short = direction == "short"
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO pf.accounts (name, base_currency, is_active)"
            " VALUES ('MAIN', 'USD', true) RETURNING id"
        )
        acct = cur.fetchone()[0]
        cur.execute(
            "INSERT INTO ref.instruments (kind, display_symbol, name, native_currency,"
            " source, retrieved_at)"
            " VALUES ('equity', 'ACME', 'Acme', %s, 'test', now()) RETURNING id",
            (currency,),
        )
        iid = cur.fetchone()[0]
        out: dict[str, int] = {"instrument": iid, "account": acct}
        lot_id = None
        if with_lot:
            cur.execute(
                "INSERT INTO pf.trades (account_id, instrument_id, side, quantity,"
                " price, currency, fees, trade_date, fx_to_usd, fx_source)"
                " VALUES (%s, %s, %s, 10, 100, %s, 0, '2026-12-01', %s, %s)"
                " RETURNING id",
                (
                    acct,
                    iid,
                    "sell_short" if is_short else "buy",
                    currency,
                    fx,
                    fx_source,
                ),
            )
            trade_id = cur.fetchone()[0]
            fx_val = fx if fx is not None else "1"
            cur.execute(
                "INSERT INTO pf.lots (account_id, instrument_id, direction,"
                " opening_trade_id, opened_at, open_quantity, closed_quantity,"
                " currency,"
                " cost_per_unit, cost_per_unit_usd)"
                " VALUES (%s, %s, %s, %s, now(), 10, 0, %s, 100, 100 * %s::numeric)"
                " RETURNING id",
                (acct, iid, direction, trade_id, currency, fx_val),
            )
            lot_id = cur.fetchone()[0]
            out["trade"] = trade_id
            out["lot"] = lot_id
        cur.execute(
            "INSERT INTO pf.orders (account_id, instrument_id, lot_id, direction,"
            " take_profit, stop_loss, level_basis, tp_price, sl_price, status)"
            " VALUES (%s, %s, %s, %s, %s, %s, 'price', %s, %s, 'active')"
            " RETURNING id",
            (acct, iid, lot_id, direction, tp, sl, tp, sl),
        )
        out["order"] = cur.fetchone()[0]
    conn.commit()
    return out


def _created(conn, order_id: int) -> dt.datetime:
    with conn.cursor() as cur:
        cur.execute("SELECT created_at FROM pf.orders WHERE id = %s", (order_id,))
        return cur.fetchone()[0]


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


def _status(conn, order_id: int) -> str:
    with conn.cursor() as cur:
        cur.execute("SELECT status FROM pf.orders WHERE id = %s", (order_id,))
        return cur.fetchone()[0]


def _run(url: str) -> dict[str, int]:
    factory = make_session_factory(url)
    with factory() as session:
        return check_active_orders(session)


def _log_rows(conn, order_id: int) -> int:
    return _count(
        conn,
        "SELECT count(*) FROM pf.integrity_log WHERE entity = 'order'"
        " AND entity_id = %s",
        (order_id,),
    )


def test_a_hit_closes_once_and_writes_one_integrity_row(conn):
    seeded = _seed(conn, tp="105", sl="95")
    created = _created(conn, seeded["order"])
    _quote(conn, seeded["instrument"], created + dt.timedelta(minutes=5), "103.00")
    _quote(conn, seeded["instrument"], created + dt.timedelta(minutes=10), "105.50")
    _quote(conn, seeded["instrument"], created + dt.timedelta(minutes=15), "90.00")

    counts = _run(DB_URL)
    assert counts["tp_hit"] == 1

    # Idempotent: a second run closes nothing again.
    again = _run(DB_URL)
    assert again["tp_hit"] == 0
    assert again["orders"] == 0

    assert _status(conn, seeded["order"]) == "tp_hit"
    closes = _count(
        conn, "SELECT count(*) FROM pf.trades WHERE close_lot_id = %s", (seeded["lot"],)
    )
    assert closes == 1
    with conn.cursor() as cur:
        cur.execute(
            "SELECT side, quantity::text, price::text, currency FROM pf.trades"
            " WHERE close_lot_id = %s",
            (seeded["lot"],),
        )
        assert cur.fetchone() == ("sell", "10.00000000", "105.00000000", "USD")
    rows = _count(
        conn,
        "SELECT count(*) FROM pf.integrity_log"
        " WHERE action = 'tp_hit' AND entity_id = %s",
        (seeded["order"],),
    )
    assert rows == 1


def test_quotes_before_booking_do_not_trigger(conn):
    seeded = _seed(conn, tp="105", sl=None)
    created = _created(conn, seeded["order"])
    _quote(conn, seeded["instrument"], created - dt.timedelta(hours=1), "120.00")
    counts = _run(DB_URL)
    assert counts["tp_hit"] == 0
    assert _count(conn, "SELECT count(*) FROM pf.integrity_log") == 0


def test_non_usd_lot_closes_once_at_the_stored_fx_with_its_source(conn):
    seeded = _seed(
        conn, currency="CAD", fx="0.75", fx_source="test:fx", tp="105", sl="95"
    )
    created = _created(conn, seeded["order"])
    _quote(conn, seeded["instrument"], created + dt.timedelta(minutes=5), "105.50")

    assert _run(DB_URL)["tp_hit"] == 1
    assert _run(DB_URL)["tp_hit"] == 0

    assert _status(conn, seeded["order"]) == "tp_hit"
    with conn.cursor() as cur:
        cur.execute(
            "SELECT currency, price::text, fx_to_usd::text, fx_source FROM pf.trades"
            " WHERE close_lot_id = %s",
            (seeded["lot"],),
        )
        rows = cur.fetchall()
    assert len(rows) == 1
    currency, price, fx, source = rows[0]
    assert (currency, price, source) == ("CAD", "105.00000000", "test:fx")
    assert str(fx).rstrip("0").rstrip(".") == "0.75"
    assert _log_rows(conn, seeded["order"]) == 1
    with conn.cursor() as cur:
        cur.execute(
            "SELECT after_value->>'close_price_usd', after_value->>'fx_source'"
            " FROM pf.integrity_log"
            " WHERE entity_id = %s",
            (seeded["order"],),
        )
        usd, src = cur.fetchone()
    assert src == "test:fx"
    assert str(usd).rstrip("0").rstrip(".") == "78.75"


def test_lot_less_order_hit_is_unavailable_and_closes_nothing(conn):
    seeded = _seed(conn, with_lot=False, tp="105", sl="95")
    created = _created(conn, seeded["order"])
    _quote(conn, seeded["instrument"], created + dt.timedelta(minutes=5), "106.00")

    first = _run(DB_URL)
    assert first["tp_hit"] == 0
    assert first["unavailable"] == 1
    assert _run(DB_URL)["tp_hit"] == 0

    assert _status(conn, seeded["order"]) == "active"
    assert _count(conn, "SELECT count(*) FROM pf.trades") == 0
    assert _log_rows(conn, seeded["order"]) == 0


def test_short_order_hit_is_unavailable_and_closes_nothing(conn):
    seeded = _seed(conn, direction="short", tp="90", sl="110")
    created = _created(conn, seeded["order"])
    _quote(conn, seeded["instrument"], created + dt.timedelta(minutes=5), "89.00")

    first = _run(DB_URL)
    assert first["tp_hit"] == 0
    assert first["unavailable"] == 1
    assert _run(DB_URL)["tp_hit"] == 0

    assert _status(conn, seeded["order"]) == "active"
    # Only the opening sell_short trade exists; no closing trade was booked.
    assert _count(conn, "SELECT count(*) FROM pf.trades") == 1
    assert (
        _count(conn, "SELECT count(*) FROM pf.trades WHERE close_lot_id IS NOT NULL")
        == 0
    )
    assert _log_rows(conn, seeded["order"]) == 0


def test_a_daily_close_past_the_level_alone_does_not_close(conn):
    """Intraday quotes are the only source for TP/SL (TRD, Decided).

    The retired daily check fired on a stored daily close. A daily close past the TP,
    with no intraday quote recorded after booking, must not close the trade, book a
    sell, write an integrity row or change the order status.
    """
    seeded = _seed(conn, tp="105", sl="95")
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
    with conn.cursor() as cur:
        cur.execute("SELECT status FROM pf.orders WHERE id = %s", (seeded["order"],))
        assert cur.fetchone()[0] == "active"
    assert _count(conn, "SELECT count(*) FROM pf.integrity_log") == 0
