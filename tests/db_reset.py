"""Shared reset for the DB-backed tests.

The test suite shares one disposable Postgres database. Test files leave rows behind, so
``alembic downgrade base`` can fail on their foreign keys, and fixtures that insert seed rows
collide with the rows the migrations already create. Every DB fixture therefore starts from a
clean slate: drop every schema, then migrate to head.
"""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[1]
ALEMBIC_INI = ROOT / "app" / "migrations" / "alembic.ini"


def alembic_config() -> Config:
    return Config(str(ALEMBIC_INI))


def reset_database(url: str) -> None:
    """Drop every user schema in the database, recreate public, and migrate to head."""
    eng = create_engine(url)
    with eng.begin() as conn:
        names = (
            conn.execute(
                text(
                    "SELECT nspname FROM pg_namespace WHERE nspname NOT LIKE 'pg\\_%' "
                    "AND nspname <> 'information_schema'"
                )
            )
            .scalars()
            .all()
        )
        for name in names:
            conn.execute(text(f'DROP SCHEMA "{name}" CASCADE'))
        conn.execute(text("CREATE SCHEMA public"))
    eng.dispose()
    command.upgrade(alembic_config(), "head")
