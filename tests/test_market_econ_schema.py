"""Schema slices market and econ (#71): round trip and ORM/migration parity.

Runs only when PF_TEST_DATABASE_URL names a disposable Postgres 17 database,
because the round trip drops and recreates the schema. Skipped otherwise.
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


@pytest.fixture
def alembic_cfg(monkeypatch):
    from alembic.config import Config

    monkeypatch.setenv("DATABASE_URL", DB_URL)
    return Config(str(ROOT / "app" / "migrations" / "alembic.ini"))


def test_market_econ_round_trip(alembic_cfg):
    from alembic import command

    command.downgrade(alembic_cfg, "base")
    command.upgrade(alembic_cfg, "head")
    command.downgrade(alembic_cfg, "base")
    command.upgrade(alembic_cfg, "head")


def test_migrations_match_orm_models(alembic_cfg):
    from alembic import command
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext
    from sqlalchemy import create_engine

    from app.api.db import (  # noqa: F401  (register tables)
        models_auth,
        models_econ,
        models_market,
        models_ops,
        models_pf,
        models_ref,
        models_source,
        models_val,
    )
    from app.api.db.base import Base

    command.downgrade(alembic_cfg, "base")
    command.upgrade(alembic_cfg, "head")
    engine = create_engine(DB_URL)
    try:
        with engine.connect() as conn:
            context = MigrationContext.configure(
                conn,
                opts={
                    "compare_type": True,
                    "include_schemas": True,
                    # procrastinate's own tables (0005) are frozen SQL, not ORM models.
                    "include_name": lambda name, type_, parent: (
                        not (
                            type_ == "table"
                            and (name or "").startswith("procrastinate")
                        )
                    ),
                },
            )
            assert compare_metadata(context, Base.metadata) == []
    finally:
        engine.dispose()
