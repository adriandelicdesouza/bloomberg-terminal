"""Migration 0011 seeds ref.currencies (issue #285).

Runs only when PF_TEST_DATABASE_URL names a disposable Postgres 17 database,
because it drops and recreates the schema. Skipped otherwise.
"""

import os
from pathlib import Path

import pytest

DB_URL = os.environ.get("PF_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not DB_URL, reason="set PF_TEST_DATABASE_URL to a disposable Postgres 17 database"
)

ROOT = Path(__file__).resolve().parents[1]
SEEDED = {"USD", "CAD", "EUR", "GBP", "JPY", "CHF", "AUD"}


@pytest.fixture
def alembic_cfg(monkeypatch):
    from alembic.config import Config

    monkeypatch.setenv("DATABASE_URL", DB_URL)
    return Config(str(ROOT / "app" / "migrations" / "alembic.ini"))


def _codes(engine):
    from sqlalchemy import text

    with engine.connect() as conn:
        return {r[0] for r in conn.execute(text("SELECT code FROM ref.currencies"))}


def test_seed_present_and_downgrade_keeps_referenced_code(alembic_cfg):
    from alembic import command
    from sqlalchemy import create_engine, text

    command.downgrade(alembic_cfg, "base")
    command.upgrade(alembic_cfg, "head")
    engine = create_engine(DB_URL)
    assert SEEDED <= _codes(engine)

    with engine.begin() as conn:
        jpy = conn.execute(
            text("SELECT minor_units FROM ref.currencies WHERE code = 'JPY'")
        ).scalar_one()
    assert jpy == 0  # ISO 4217: yen has no minor unit

    # A referenced code survives the downgrade; unreferenced seeded codes are removed.
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO ref.instruments (kind, display_symbol, name, "
                "native_currency, source) "
                "VALUES ('equity', 'SEEDTST', 'Seed test', 'USD', 'test')"
            )
        )
    command.downgrade(alembic_cfg, "0010")
    remaining = _codes(engine)
    assert "USD" in remaining
    assert not (SEEDED - {"USD"}) & remaining

    command.upgrade(alembic_cfg, "head")
    assert SEEDED <= _codes(engine)
    with engine.begin() as conn:
        conn.execute(
            text("DELETE FROM ref.instruments WHERE display_symbol = 'SEEDTST'")
        )
