"""Alembic environment for the platform database (Postgres 17).

Connection resolution, first match wins:

1. ``DATABASE_URL`` (SQLAlchemy URL, ``postgresql+psycopg://...``).
2. ``PGHOST``, ``PGPORT``, ``PGDATABASE``, ``PGUSER`` plus the password read
   from the file named by ``PGPASSWORD_FILE`` or ``POSTGRES_PASSWORD_FILE``.
   The password is read from the file and never printed.
"""

from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool
from sqlalchemy.engine import URL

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

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = (
    Base.metadata
)  # ORM models mirror the migrations; used by autogenerate.


def _read_secret(path: str) -> str:
    with open(path, encoding="utf-8") as handle:
        value = handle.read().strip()
    if not value:
        raise RuntimeError(f"password file {path} is empty")
    return value


def _database_url() -> URL | str:
    url = os.environ.get("DATABASE_URL")
    if url:
        return url

    password_file = os.environ.get("PGPASSWORD_FILE") or os.environ.get(
        "POSTGRES_PASSWORD_FILE"
    )
    if not password_file:
        raise RuntimeError(
            "set DATABASE_URL, or PGPASSWORD_FILE / POSTGRES_PASSWORD_FILE"
        )
    return URL.create(
        "postgresql+psycopg",
        username=os.environ.get("PGUSER", "platform"),
        password=_read_secret(password_file),
        host=os.environ.get("PGHOST", "localhost"),
        port=int(os.environ.get("PGPORT", "5432")),
        database=os.environ.get("PGDATABASE", "platform"),
    )


def run_migrations_offline() -> None:
    """Emit SQL to stdout without connecting."""
    url = _database_url()
    context.configure(
        url=url.render_as_string(hide_password=False) if isinstance(url, URL) else url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Apply migrations over a live connection."""
    engine = create_engine(_database_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
