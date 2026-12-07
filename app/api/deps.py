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
from sqlalchemy.orm import Session, sessionmaker


def database_url() -> str:
    url = os.environ.get("PF_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError(
            "set PF_DATABASE_URL (a Postgres 17 URL) for the platform API"
        )
    return url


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
