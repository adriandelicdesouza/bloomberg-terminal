"""Database URL and session factory for worker jobs that run API-side rules.

The worker image does not ship app/api/deps, so the API URL rules are repeated here:
PF_DATABASE_URL, DATABASE_URL, or PG* env plus the password file.
"""

from __future__ import annotations

import os


def database_url() -> str:
    """Same URL rules as the API (PF_DATABASE_URL, DATABASE_URL, or PG* plus the
    password file). Duplicated because the worker image does not ship app/api/deps.
    """

    from sqlalchemy.engine import URL

    url = os.environ.get("PF_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if url:
        return url
    pw_file = os.environ.get("PGPASSWORD_FILE") or os.environ.get(
        "POSTGRES_PASSWORD_FILE"
    )
    if not pw_file:
        raise RuntimeError("set DATABASE_URL, or PGPASSWORD_FILE for the worker")
    with open(pw_file, encoding="utf-8") as fh:
        password = fh.read().strip()
    return URL.create(
        "postgresql+psycopg",
        username=os.environ.get("PGUSER", "platform"),
        password=password,
        host=os.environ.get("PGHOST", "localhost"),
        port=int(os.environ.get("PGPORT", "5432")),
        database=os.environ.get("PGDATABASE", "platform"),
    ).render_as_string(hide_password=False)


def make_session_factory(url: str):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    return sessionmaker(
        bind=create_engine(url, pool_pre_ping=True), expire_on_commit=False
    )
