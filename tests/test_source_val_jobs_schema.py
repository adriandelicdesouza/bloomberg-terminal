"""Schema slices source, fin, val, sig, jobs, notify, ai, fx (#72).

Runs only when PF_TEST_DATABASE_URL names a disposable Postgres 17 database,
because the round trip drops and recreates the schema. Skipped otherwise.
"""

import os
from pathlib import Path

import pytest

DB_URL = os.environ.get("PF_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not DB_URL, reason="set PF_TEST_DATABASE_URL to a disposable Postgres 17 database"
)

ROOT = Path(__file__).resolve().parents[1]
SCHEMAS = ("source", "fin", "val", "sig", "jobs", "notify", "ai", "fx")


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


def _schemas(engine):
    from sqlalchemy import text

    with engine.connect() as conn:
        rows = conn.execute(text("SELECT schema_name FROM information_schema.schemata"))
        return {r[0] for r in rows}


def test_round_trip_through_0003(alembic_cfg, engine):
    from alembic import command

    command.downgrade(alembic_cfg, "base")
    command.upgrade(alembic_cfg, "head")
    assert set(SCHEMAS) <= _schemas(engine)
    command.downgrade(alembic_cfg, "0003")
    assert not set(SCHEMAS) & _schemas(engine)
    command.upgrade(alembic_cfg, "head")
    assert set(SCHEMAS) <= _schemas(engine)


def test_provider_fetches_are_append_only(alembic_cfg, engine):
    import sqlalchemy as sa
    from alembic import command

    command.downgrade(alembic_cfg, "base")
    command.upgrade(alembic_cfg, "head")
    with engine.begin() as conn:
        conn.execute(
            sa.text(
                "INSERT INTO source.providers (code, name, kind) "
                "VALUES ('sec', 'SEC EDGAR', 'official')"
            )
        )
        conn.execute(
            sa.text(
                "INSERT INTO source.provider_fetches (provider_code, url) "
                "VALUES ('sec', 'https://example.invalid/x')"
            )
        )
    for stmt in (
        "UPDATE source.provider_fetches SET url = 'y'",
        "DELETE FROM source.provider_fetches",
        "TRUNCATE source.provider_fetches CASCADE",
    ):
        with pytest.raises(sa.exc.DBAPIError, match="append-only"):
            with engine.begin() as conn:
                conn.execute(sa.text(stmt))


def test_bad_enum_values_are_rejected(alembic_cfg, engine):
    import sqlalchemy as sa
    from alembic import command

    command.downgrade(alembic_cfg, "base")
    command.upgrade(alembic_cfg, "head")
    with pytest.raises(sa.exc.IntegrityError):
        with engine.begin() as conn:
            conn.execute(
                sa.text(
                    "INSERT INTO ai.drafts (kind, subject, body, model, provider) "
                    "VALUES ('execute_trade', 's', 'b', 'm', 'api')"
                )
            )


def test_instrument_location_address_columns_round_trip(alembic_cfg, engine):
    """Migration 0006 (#254): structured address columns on ref.instrument_locations."""
    import sqlalchemy as sa
    from alembic import command

    cols = {
        "street1",
        "street2",
        "city",
        "state_or_country",
        "state_or_country_description",
        "zip_code",
    }

    def _present():
        with engine.connect() as conn:
            rows = conn.execute(
                sa.text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = 'ref' AND table_name = 'instrument_locations'"
                )
            )
            return {r[0] for r in rows}

    command.downgrade(alembic_cfg, "base")
    command.upgrade(alembic_cfg, "head")
    assert cols <= _present()
    command.downgrade(alembic_cfg, "0005")
    assert not cols & _present()
    assert {"kind", "address", "lat", "lon", "as_of", "source"} <= _present()
    command.upgrade(alembic_cfg, "head")
    assert cols <= _present()
