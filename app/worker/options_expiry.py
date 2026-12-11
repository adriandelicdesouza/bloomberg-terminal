"""Job: option expiry, exercise and cash settlement (TRD, options section).

Runs once per weekday after the close, after ``prices_fx_daily`` has stored the
underlying closes. The rules are in ``app.api.option_expiry``. The key is per day, and
a position the rules have already settled is no longer open in the ledger, so a rerun
writes nothing new.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from zoneinfo import ZoneInfo

from app.api.option_expiry import run_expiry
from app.worker.jobs import Job, register, slot_key


def database_url() -> str:
    """Same URL rules as the API (PF_DATABASE_URL, DATABASE_URL, or PG* plus the
    password file). Duplicated here because the worker image does not ship app/api/deps.
    """
    import os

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


NAME = "options_expiry"
TZ = ZoneInfo("America/Toronto")


def _job(params: Mapping[str, Any]) -> Mapping[str, int]:
    today = params["slot"].astimezone(TZ).date()
    factory = make_session_factory(database_url())
    with factory() as session:
        counts = run_expiry(session, today).as_dict()
        session.commit()
    return counts


register(Job(NAME, _job, slot_key(NAME, "day")))
