"""Schema slice pf (#70): migration round trip and append-only trades and cash.

Runs only when PF_TEST_DATABASE_URL names a disposable Postgres 17 database,
because the round trip drops and recreates the schema. CI's migrations job
covers the round trip on its own service container. Skipped otherwise.
"""

import os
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

SEED = [
    "INSERT INTO ref.currencies (code, name, minor_units, source) "
    "VALUES ('USD', 'US Dollar', 2, 'test') ON CONFLICT (code) DO NOTHING",
    "INSERT INTO ref.exchanges (mic, name, timezone, calendar_id, source) "
    "VALUES ('XNYS', 'NYSE', 'America/New_York', 'XNYS', 'test')",
    "INSERT INTO ref.instruments "
    "(kind, display_symbol, name, native_currency, exchange_id, source) "
    "SELECT 'equity', 'TST', 'Test', 'USD', id, 'test' "
    "FROM ref.exchanges WHERE mic = 'XNYS'",
    "INSERT INTO pf.accounts (name) VALUES ('test-account')",
    "INSERT INTO pf.trades "
    "(account_id, instrument_id, side, quantity, price, currency, trade_date) "
    "SELECT a.id, i.id, 'buy', 10, 100, 'USD', DATE '2026-01-02' "
    "FROM pf.accounts a, ref.instruments i "
    "WHERE a.name = 'test-account' AND i.display_symbol = 'TST'",
    "INSERT INTO pf.cash_ledger "
    "(account_id, currency, amount, kind, entry_date) "
    "SELECT id, 'USD', 1000, 'deposit', DATE '2026-01-01' "
    "FROM pf.accounts WHERE name = 'test-account'",
]

MUTATIONS = [
    "UPDATE pf.trades SET price = 1",
    "DELETE FROM pf.trades",
    "UPDATE pf.cash_ledger SET amount = 1",
    "DELETE FROM pf.cash_ledger",
    # trades is referenced by lots, so TRUNCATE on it fails on the FK first.
    "TRUNCATE pf.cash_ledger",
]


@pytest.fixture
def alembic_cfg(monkeypatch):
    from alembic.config import Config

    monkeypatch.setenv("DATABASE_URL", DB_URL)
    return Config(str(ROOT / "app" / "migrations" / "alembic.ini"))


def test_round_trip_upgrade_downgrade_upgrade(alembic_cfg):
    from alembic import command

    command.downgrade(alembic_cfg, "base")
    command.upgrade(alembic_cfg, "head")
    command.downgrade(alembic_cfg, "base")
    command.upgrade(alembic_cfg, "head")


def test_trades_and_cash_reject_update_and_delete(alembic_cfg):
    from alembic import command
    from sqlalchemy import create_engine, text
    from sqlalchemy.exc import DBAPIError

    command.downgrade(alembic_cfg, "base")
    command.upgrade(alembic_cfg, "head")
    engine = create_engine(DB_URL)
    conn = engine.connect()
    trans = conn.begin()
    try:
        for sql in SEED:
            conn.execute(text(sql))
        for sql in MUTATIONS:
            nested = conn.begin_nested()
            with pytest.raises(DBAPIError, match="append-only"):
                conn.execute(text(sql))
            nested.rollback()
    finally:
        trans.rollback()
        conn.close()
        engine.dispose()
        command.downgrade(alembic_cfg, "base")
        command.upgrade(alembic_cfg, "head")
