"""Shared value wrapper and lookups for the options and surface routes (#214, #215).

Every value that can be missing is a ``Val``: ``ok`` or ``stale`` with a decimal
string, ``source`` and ``as_of``, or ``unavailable`` / ``warming_up`` with a reason.
Nothing is filled in. A missing market input is reported as unavailable with the
reason, never as zero.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.api.db.models_market import PriceDaily, VolSurface, VolSurfaceInput
from app.api.db.models_ref import Instrument


class OkVal(BaseModel):
    status: Literal["ok"]
    value: str
    source: str
    as_of: str | None
    flags: list[str] = Field(default_factory=list)


class StaleVal(BaseModel):
    status: Literal["stale"]
    value: str
    source: str
    as_of: str | None
    reason: str
    flags: list[str] = Field(default_factory=list)


class MissingVal(BaseModel):
    status: Literal["unavailable", "warming_up"]
    reason: str
    source: str | None = None
    as_of: str | None = None


Val = OkVal | StaleVal | MissingVal


def ok(
    value: Any, source: str, as_of: str | dt.date | None, flags: list[str] | None = None
) -> dict:
    """An ok Val. Decimals are written as plain decimal strings (no exponent)."""
    return {
        "status": "ok",
        "value": text_value(value),
        "source": source,
        "as_of": as_of_text(as_of),
        "flags": flags or [],
    }


def missing(
    reason: str,
    source: str | None = None,
    as_of: str | dt.date | None = None,
    status: str = "unavailable",
) -> dict:
    return {
        "status": status,
        "reason": reason,
        "source": source,
        "as_of": as_of_text(as_of),
    }


def text_value(value: Any) -> str:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, dt.date):
        return value.isoformat()
    return str(value)


def as_of_text(value: str | dt.date | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value.isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    return value


def resolve_underlying(session: Session, symbol: str) -> Instrument | None:
    """The active equity or ETF with this display symbol, or None."""
    return session.scalar(
        select(Instrument)
        .where(
            Instrument.display_symbol == symbol.upper(),
            Instrument.kind.in_(("equity", "etf")),
            Instrument.is_active.is_(True),
        )
        .order_by(Instrument.id)
        .limit(1)
    )


def latest_close(
    session: Session, instrument_id: int, on_or_before: dt.date
) -> PriceDaily | None:
    return session.scalar(
        select(PriceDaily)
        .where(
            PriceDaily.instrument_id == instrument_id,
            PriceDaily.trade_date <= on_or_before,
        )
        .order_by(PriceDaily.trade_date.desc())
        .limit(1)
    )


def dec_str(value: Any) -> str:
    """A float or Decimal model output as a plain decimal string, 10 places."""
    return format(Decimal(str(value)).quantize(Decimal("1e-10")), "f")


def latest_surface_input(
    session: Session,
    underlying_id: int,
    expiry: dt.date,
    asof_before: dt.datetime | None = None,
) -> VolSurfaceInput | None:
    """Newest stored surface input (forward, rate, dividends, borrow), or None."""
    stmt = (
        select(VolSurfaceInput)
        .join(VolSurface, VolSurface.id == VolSurfaceInput.surface_id)
        .where(
            VolSurface.underlying_id == underlying_id, VolSurfaceInput.expiry == expiry
        )
    )
    if asof_before is not None:
        stmt = stmt.where(VolSurface.as_of_ts < asof_before)
    return session.scalar(stmt.order_by(VolSurface.as_of_ts.desc()).limit(1))


def request_hydrate(session: Session, instrument_id: int, reason: str) -> None:
    """Ask the worker to load this security soon (on-demand, #on-demand-hydrate).

    Writes one ``hydrate_requested`` row per instrument per hour. The hydrate job
    serves these first. A duplicate request is a no-op, so repeated page loads
    cost nothing extra.
    """
    try:
        _write_hydrate_request(session, instrument_id, reason)
    except Exception:  # a page must not fail because a fetch could not be queued
        session.rollback()


def _write_hydrate_request(session: Session, instrument_id: int, reason: str) -> None:
    session.execute(
        text(
            """
            INSERT INTO jobs.data_quality (instrument_id, flag, detail)
            SELECT :iid, 'hydrate_requested', :detail
            WHERE NOT EXISTS (
              SELECT 1 FROM jobs.data_quality
              WHERE instrument_id = :iid AND flag = 'hydrate_requested'
                AND created_at > now() - interval '1 hour')
            """
        ),
        {"iid": instrument_id, "detail": reason[:200]},
    )
    session.commit()
