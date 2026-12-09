"""Schema slice pf additions (#261): migration 0007, constraints, and the loader.

Runs only when PF_TEST_DATABASE_URL names a disposable Postgres 17 database,
because the round trip drops and recreates the schema.
"""

import os
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest

DB_URL = os.environ.get("PF_TEST_DATABASE_URL")


@pytest.fixture(autouse=True)
def _clean_database(monkeypatch):
    """Start every test from a migrated, empty database (see tests/db_reset.py)."""
    if not DB_URL:
        return
    from tests.db_reset import reset_database

    monkeypatch.setenv("DATABASE_URL", DB_URL)
    reset_database(DB_URL)


pytestmark = pytest.mark.skipif(
    not DB_URL, reason="set PF_TEST_DATABASE_URL to a disposable Postgres 17 database"
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def alembic_cfg(monkeypatch):
    from alembic.config import Config

    monkeypatch.setenv("DATABASE_URL", DB_URL)
    return Config(str(ROOT / "app" / "migrations" / "alembic.ini"))


@pytest.fixture
def engine():
    from sqlalchemy import create_engine

    eng = create_engine(DB_URL)
    yield eng
    eng.dispose()


@pytest.fixture
def txn(engine):
    """A connection whose work is rolled back, so the schema can be downgraded."""
    conn = engine.connect()
    trans = conn.begin()
    try:
        yield conn
    finally:
        trans.rollback()
        conn.close()


def _reset(alembic_cfg):
    from alembic import command

    command.downgrade(alembic_cfg, "base")
    command.upgrade(alembic_cfg, "head")


def test_round_trip_through_0007(alembic_cfg, engine):
    from alembic import command
    from sqlalchemy import inspect

    command.downgrade(alembic_cfg, "base")
    command.upgrade(alembic_cfg, "head")
    command.downgrade(alembic_cfg, "0006")
    assert "option_events" not in inspect(engine).get_table_names(schema="pf")
    command.upgrade(alembic_cfg, "head")
    assert "option_events" in inspect(engine).get_table_names(schema="pf")


SEED = [
    "INSERT INTO ref.currencies (code, name, minor_units, source) "
    "VALUES ('USD', 'US Dollar', 2, 'test'), ('CAD', 'Canadian Dollar', 2, 'test') "
    "ON CONFLICT (code) DO NOTHING",
    "INSERT INTO ref.exchanges (mic, name, timezone, calendar_id, source) "
    "VALUES ('XNYS', 'NYSE', 'America/New_York', 'XNYS', 'test')",
    "INSERT INTO ref.instruments "
    "(kind, display_symbol, name, native_currency, exchange_id, source) "
    "SELECT 'equity', 'STK', 'Stock', 'USD', id, 'test' FROM ref.exchanges",
    "INSERT INTO ref.instruments "
    "(kind, display_symbol, name, native_currency, exchange_id, source) "
    "SELECT 'option', 'STK-C50', 'Call', 'USD', id, 'test' FROM ref.exchanges",
    "INSERT INTO ref.instruments "
    "(kind, display_symbol, name, native_currency, exchange_id, source) "
    "SELECT 'option', 'STK-C60', 'Call 60', 'USD', id, 'test' FROM ref.exchanges",
    "INSERT INTO ref.option_contracts "
    '(instrument_id, underlying_instrument_id, "right", strike, expiry, style, '
    "multiplier, source) "
    "SELECT o.id, s.id, 'C', 50, DATE '2026-03-20', 'American', 100, 'test' "
    "FROM ref.instruments o, ref.instruments s "
    "WHERE o.display_symbol = 'STK-C50' AND s.display_symbol = 'STK'",
    "INSERT INTO ref.option_contracts "
    '(instrument_id, underlying_instrument_id, "right", strike, expiry, style, '
    "multiplier, source) "
    "SELECT o.id, s.id, 'C', 60, DATE '2026-02-20', 'American', 100, 'test' "
    "FROM ref.instruments o, ref.instruments s "
    "WHERE o.display_symbol = 'STK-C60' AND s.display_symbol = 'STK'",
    "INSERT INTO pf.accounts (name) VALUES ('acct')",
]


def _id(conn, symbol):
    from sqlalchemy import text

    return conn.execute(
        text("SELECT id FROM ref.instruments WHERE display_symbol = :s"), {"s": symbol}
    ).scalar_one()


def _acct(conn):
    from sqlalchemy import text

    return conn.execute(text("SELECT id FROM pf.accounts")).scalar_one()


def test_new_constraints_reject_bad_rows(alembic_cfg, engine, txn):
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError

    _reset(alembic_cfg)
    conn = txn
    for sql in SEED:
        conn.execute(text(sql))
    stk = _id(conn, "STK")
    acct = _acct(conn)
    bad = [
        # option expiry must not name an underlying or a right
        (
            "INSERT INTO pf.option_events (account_id, option_instrument_id, "
            "underlying_instrument_id, event_kind, quantity, multiplier, currency, "
            "event_date) VALUES (:a, :o, :s, 'expire', 1, 100, 'USD', '2026-03-20')",
            {"a": acct, "o": _id(conn, "STK-C50"), "s": stk},
        ),
        # assignment needs underlying, right and strike
        (
            "INSERT INTO pf.option_events (account_id, option_instrument_id, "
            "event_kind, quantity, multiplier, currency, event_date) "
            "VALUES (:a, :o, 'assign', 1, 100, 'USD', '2026-03-20')",
            {"a": acct, "o": _id(conn, "STK-C50")},
        ),
        # ROC on a non-USD distribution needs a rate
        (
            "INSERT INTO pf.corporate_actions (instrument_id, kind, ex_date, amount, "
            "currency, source) VALUES (:s, 'return_of_capital', '2026-03-01', 1, "
            "'CAD', 'test')",
            {"s": stk},
        ),
        # a new non-USD cash row needs fx_to_usd
        (
            "INSERT INTO pf.cash_ledger (account_id, currency, amount, kind, "
            "entry_date) VALUES (:a, 'CAD', 10, 'deposit', '2026-01-01')",
            {"a": acct},
        ),
        # orders need a direction
        (
            "INSERT INTO pf.orders (account_id, instrument_id, take_profit, "
            "level_basis, direction, tp_price) VALUES (:a, :s, 10, 'price', "
            "'sideways', 10)",
            {"a": acct, "s": stk},
        ),
    ]
    for sql, params in bad:
        with pytest.raises(IntegrityError):
            with conn.begin_nested():
                conn.execute(text(sql), params)


def test_option_events_are_append_only(alembic_cfg, engine, txn):
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    _reset(alembic_cfg)
    conn = txn
    for sql in SEED:
        conn.execute(text(sql))
    conn.execute(
        text(
            "INSERT INTO pf.option_events (account_id, option_instrument_id, "
            "event_kind, quantity, multiplier, currency, event_date) "
            "VALUES (:a, :o, 'expire', 1, 100, 'USD', '2026-02-20')"
        ),
        {"a": _acct(conn), "o": _id(conn, "STK-C60")},
    )
    for sql in (
        "UPDATE pf.option_events SET quantity = 2",
        "DELETE FROM pf.option_events",
        "TRUNCATE pf.option_events",
    ):
        with pytest.raises(DBAPIError, match="append-only"):
            with conn.begin_nested():
                conn.execute(text(sql))


def test_loader_round_trip_matches_ledger(alembic_cfg, engine, txn):
    """Rows written through SQL load to the same ledger as hand-built events."""
    from portfolio.ledger import (
        Assign,
        CashDividend,
        Expire,
        ReturnOfCapital,
        Trade,
        build_ledger,
    )
    from sqlalchemy import text
    from sqlalchemy.orm import Session

    from app.api.db.pf_loader import (
        CORPORATE_ACTION_ID_OFFSET,
        OPTION_ID_OFFSET,
        load_events,
    )

    _reset(alembic_cfg)
    conn = txn
    for sql in SEED:
        conn.execute(text(sql))
    stk, c50, c60 = _id(conn, "STK"), _id(conn, "STK-C50"), _id(conn, "STK-C60")
    acct = _acct(conn)
    trades = [
        # id, side, instrument, qty, price, date
        (1, "buy", stk, 10, 100, "2026-01-02"),
        (2, "buy", c50, 1, 2, "2026-01-03"),
        (3, "buy", c60, 1, 1, "2026-01-05"),
        (4, "sell", stk, 4, 110, "2026-01-20"),
    ]
    for tid, side, inst, qty, price, day in trades:
        conn.execute(
            text(
                "INSERT INTO pf.trades (id, account_id, instrument_id, side, "
                "quantity, price, currency, trade_date) VALUES "
                "(:id, :a, :i, :side, :q, :p, 'USD', :d)"
            ),
            {
                "id": tid,
                "a": acct,
                "i": inst,
                "side": side,
                "q": qty,
                "p": price,
                "d": day,
            },
        )
    conn.execute(
        text(
            "INSERT INTO pf.option_events (account_id, option_instrument_id, "
            "event_kind, quantity, multiplier, currency, event_date) "
            "VALUES (:a, :o, 'expire', 1, 100, 'USD', '2026-02-20')"
        ),
        {"a": acct, "o": c60},
    )
    conn.execute(
        text(
            "INSERT INTO pf.option_events (account_id, option_instrument_id, "
            "underlying_instrument_id, event_kind, option_right, strike, quantity, "
            "multiplier, currency, event_date) VALUES (:a, :o, :s, 'exercise', "
            "'call', 50, 1, 100, 'USD', '2026-03-10')"
        ),
        {"a": acct, "o": c50, "s": stk},
    )
    conn.execute(
        text(
            "INSERT INTO pf.corporate_actions (instrument_id, kind, ex_date, amount, "
            "currency, source) VALUES (:s, 'return_of_capital', '2026-03-01', 1.5, "
            "'USD', 'test')"
        ),
        {"s": stk},
    )
    # A cash dividend on the same stock, to cover the other mapped kind.
    conn.execute(
        text(
            "INSERT INTO pf.corporate_actions (instrument_id, kind, ex_date, amount, "
            "currency, source) VALUES (:s, 'cash_dividend', '2026-02-15', 0.25, "
            "'USD', 'test')"
        ),
        {"s": stk},
    )

    loaded = load_events(Session(bind=conn))

    stock, call50, call60 = str(stk), str(c50), str(c60)
    o = OPTION_ID_OFFSET
    c = CORPORATE_ACTION_ID_OFFSET
    expected = [
        Trade(1, "acct", stock, "buy", D(10), D(100), date(2026, 1, 2)),
        Trade(
            2,
            "acct",
            call50,
            "buy",
            D(1),
            D(2),
            date(2026, 1, 3),
            multiplier=D(100),
            cash_kind="option_premium",
        ),
        Trade(
            3,
            "acct",
            call60,
            "buy",
            D(1),
            D(1),
            date(2026, 1, 5),
            multiplier=D(100),
            cash_kind="option_premium",
        ),
        Trade(4, "acct", stock, "sell", D(4), D(110), date(2026, 1, 20)),
        Expire(o + 1, "acct", call60, D(1), date(2026, 2, 20), multiplier=D(100)),
        CashDividend(c + 2, stock, D("0.25"), date(2026, 2, 15)),
        ReturnOfCapital(c + 1, stock, D("1.5"), date(2026, 3, 1)),
        Assign(
            o + 2,
            "acct",
            call50,
            stock,
            "call",
            D(1),
            D(50),
            date(2026, 3, 10),
            multiplier=D(100),
        ),
    ]
    assert len(loaded) == len(expected)
    assert build_ledger(loaded) == build_ledger(expected)
