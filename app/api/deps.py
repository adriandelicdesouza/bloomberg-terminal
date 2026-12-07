"""Database session and money-parsing helpers shared by the routers.

Money is Decimal end to end. Requests carry decimal strings and responses
return them. JSON floats are rejected on input.
"""

from __future__ import annotations

import datetime as dt
import os
from collections.abc import Iterator
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request
from pydantic import BeforeValidator
from sqlalchemy import create_engine
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session, sessionmaker


def database_url() -> str:
    """Database URL from PF_DATABASE_URL or DATABASE_URL, else composed from PG* env and
    the password file (PGPASSWORD_FILE), the way the compose services are configured.
    The password is read from the file at call time and never written anywhere."""
    url = os.environ.get("PF_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if url:
        return url
    pw_file = os.environ.get("PGPASSWORD_FILE") or os.environ.get(
        "POSTGRES_PASSWORD_FILE"
    )
    if not pw_file:
        raise RuntimeError(
            "set PF_DATABASE_URL (a Postgres 17 URL), or PGPASSWORD_FILE for the API"
        )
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


def make_session_factory(url: str) -> sessionmaker[Session]:
    return sessionmaker(
        bind=create_engine(url, pool_pre_ping=True), expire_on_commit=False
    )


def get_session(request: Request) -> Iterator[Session]:
    factory = request.app.state.session_factory
    if factory is None:
        factory = make_session_factory(database_url())
        request.app.state.session_factory = factory
    with factory() as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]


def _require_decimal_string(value: Any) -> Any:
    if not isinstance(value, str):
        raise ValueError("money must be a decimal string, not a JSON number")
    try:
        Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"not a decimal: {value!r}") from exc
    return value


DecimalStr = Annotated[str, BeforeValidator(_require_decimal_string)]


def dec(value: str) -> Decimal:
    return Decimal(value)


def money(value: Decimal | None) -> str | None:
    return None if value is None else format(value, "f")


def iso(value: dt.date | dt.datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def unavailable(reason: str, **extra: Any) -> dict[str, Any]:
    """A tagged unavailable state: the data is missing, not zero."""
    return {"status": "unavailable", "reason": reason, "items": [], **extra}


def not_found(what: str) -> HTTPException:
    return HTTPException(status_code=404, detail={"code": "not_found", "what": what})
