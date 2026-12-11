"""Store and read daily FX rates in ``market.fx_daily`` (#97, D4, D30).

Every stored rate is ``base``/``quote`` with ``quote = 'USD'``: ``rate`` is USD per
one unit of ``base``. The table is keyed by ``(base, quote, rate_date)`` with no
source in the key (R7). A rerun from a fallback source overwrites the row, and
``source`` and ``retrieved_at`` are updated with it.

``fx_to_usd`` returns the USD rate for a currency on a date. If the rate for that
date is missing, the most recent earlier rate is used (previous business day in
practice) and the result carries ``fx_missing``. It is never silently filled. A rate
older than ``MAX_LOOKBACK_DAYS`` is an error.

Domain methods return ``Result`` and never raise for a missing rate (D30).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal

from platform_data.provider import Observation
from platform_data.result import Err, Ok, Result
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.api.db.models_market import FxDaily

USD = "USD"
MAX_LOOKBACK_DAYS = 7
FLAG_FX_MISSING = "fx_missing"


@dataclass(frozen=True, slots=True)
class FxError:
    """A failed FX operation. ``kind`` is ``not_found``, ``bad_data`` or ``store``."""

    kind: str
    message: str


@dataclass(frozen=True, slots=True)
class FxToUsd:
    """USD per one unit of ``currency`` on ``requested``.

    ``rate_date`` is the date of the stored rate actually used. It differs from
    ``requested`` only when ``fx_missing`` is set.
    """

    currency: str
    requested: dt.date
    rate_date: dt.date
    rate: Decimal
    source: str
    retrieved_at: datetime
    flags: frozenset[str] = field(default_factory=frozenset)


def upsert_fx_daily(
    session: Session,
    base: str,
    observations: Sequence[Observation],
    *,
    quote: str = USD,
) -> Result[int, FxError]:
    """Upsert rates for ``base``/``quote``. Rows with no value are skipped, not stored.

    Returns the number of rows written. ``base`` and ``quote`` must exist in
    ``ref.currencies`` (foreign keys).
    """
    if base == quote:
        return Err(FxError("bad_data", "base and quote must differ"))
    rows: list[dict[str, object]] = []
    for obs in observations:
        if obs.value is None or obs.value <= 0:
            continue
        rows.append(
            {
                "base": base,
                "quote": quote,
                "rate_date": obs.as_of,
                "rate": obs.value,
                "source": obs.source,
                "retrieved_at": obs.retrieved_at,
            }
        )
    if not rows:
        return Ok(0)
    stmt = insert(FxDaily).values(rows)
    stmt = stmt.on_conflict_do_update(
        constraint="uq_fx_daily_key",
        set_={
            "rate": stmt.excluded.rate,
            "source": stmt.excluded.source,
            "retrieved_at": stmt.excluded.retrieved_at,
        },
    )
    try:
        session.execute(stmt)
    except Exception as exc:  # the domain boundary does not raise (D30)
        return Err(FxError("store", type(exc).__name__))
    return Ok(len(rows))


def fx_to_usd(
    session: Session, currency: str, day: dt.date
) -> Result[FxToUsd, FxError]:
    """USD per one unit of ``currency`` on ``day``, with ``fx_missing`` when the
    exact day has no stored rate."""
    if currency == USD:
        return Ok(
            FxToUsd(
                currency=USD,
                requested=day,
                rate_date=day,
                rate=Decimal(1),
                source="identity",
                retrieved_at=datetime.now(UTC),
            )
        )
    earliest = day - dt.timedelta(days=MAX_LOOKBACK_DAYS)
    row = session.execute(
        select(FxDaily)
        .where(
            FxDaily.base == currency,
            FxDaily.quote == USD,
            FxDaily.rate_date <= day,
            FxDaily.rate_date >= earliest,
        )
        .order_by(FxDaily.rate_date.desc())
        .limit(1)
    ).scalar_one_or_none()
    if row is None:
        return Err(
            FxError(
                "not_found",
                f"no {currency}/USD rate within {MAX_LOOKBACK_DAYS} days of {day}",
            )
        )
    flags = frozenset() if row.rate_date == day else frozenset({FLAG_FX_MISSING})
    return Ok(
        FxToUsd(
            currency=currency,
            requested=day,
            rate_date=row.rate_date,
            rate=row.rate,
            source=row.source,
            retrieved_at=row.retrieved_at,
            flags=flags,
        )
    )


def stored_rate_on(session: Session, currency: str, day: dt.date) -> FxDaily | None:
    """The stored ``currency``/USD row for exactly ``day``, or None. No fallback."""
    return session.scalar(
        select(FxDaily).where(
            FxDaily.base == currency,
            FxDaily.quote == USD,
            FxDaily.rate_date == day,
        )
    )
