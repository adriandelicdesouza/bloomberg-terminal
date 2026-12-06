"""ORM models for schema ``econ`` (economic series and prediction markets).

Table definitions mirror app/migrations/versions/0003_market_econ.py. Alembic
remains the source of truth for DDL; these models are for typed access.

Observations are stored per vintage (realtime start), so revisions never
overwrite earlier values. Every row carries ``source`` and ``retrieved_at``.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Numeric,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.api.db.base import Base

SCHEMA = "econ"


class _Provenance:
    source: Mapped[str] = mapped_column(Text)
    retrieved_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


def _pk() -> Any:
    return mapped_column(BigInteger, Identity(), primary_key=True)


class Series(_Provenance, Base):
    __tablename__ = "series"
    __table_args__ = {"schema": SCHEMA}

    id: Mapped[str] = mapped_column(Text, primary_key=True)  # e.g. FRED:DGS10
    title: Mapped[str] = mapped_column(Text)
    frequency: Mapped[str] = mapped_column(Text)
    units: Mapped[str] = mapped_column(Text)
    seasonal_adjustment: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)


class Observation(_Provenance, Base):
    __tablename__ = "observations"
    __table_args__ = (
        UniqueConstraint(
            "series_id", "obs_date", "vintage", name="uq_observations_key"
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = _pk()
    series_id: Mapped[str] = mapped_column(Text, ForeignKey(f"{SCHEMA}.series.id"))
    obs_date: Mapped[dt.date] = mapped_column(Date)
    value: Mapped[Decimal | None] = mapped_column(Numeric(24, 8))
    vintage: Mapped[dt.date] = mapped_column(Date)


class PredMarket(_Provenance, Base):
    __tablename__ = "pred_markets"
    __table_args__ = (
        UniqueConstraint("venue", "market_id", name="uq_pred_markets_key"),
        CheckConstraint(
            "venue IN ('kalshi', 'polymarket')", name="ck_pred_markets_venue"
        ),
        CheckConstraint(
            "linked_code IS NULL OR linked_code IN "
            "('WIRP', 'ECO', 'RATES', 'FX', 'PORT')",
            name="ck_pred_markets_linked_code",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = _pk()
    venue: Mapped[str] = mapped_column(Text)
    market_id: Mapped[str] = mapped_column(Text)
    event: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    close_time: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    linked_code: Mapped[str | None] = mapped_column(Text)


class PredPrice(_Provenance, Base):
    __tablename__ = "pred_prices"
    __table_args__ = (
        UniqueConstraint("market_id", "ts", name="uq_pred_prices_key"),
        CheckConstraint(
            "yes_price IS NULL OR (yes_price >= 0 AND yes_price <= 1)",
            name="ck_pred_prices_yes",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = _pk()
    market_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey(f"{SCHEMA}.pred_markets.id")
    )
    ts: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    yes_price: Mapped[Decimal | None] = mapped_column(Numeric(10, 6))
    volume: Mapped[Decimal | None] = mapped_column(Numeric(24, 4))
    open_interest: Mapped[Decimal | None] = mapped_column(Numeric(24, 4))


class FomcProbability(_Provenance, Base):
    __tablename__ = "fomc_probabilities"
    __table_args__ = (
        UniqueConstraint(
            "meeting_date", "source", "ts", name="uq_fomc_probabilities_key"
        ),
        CheckConstraint(
            "(p_cut IS NULL OR p_cut BETWEEN 0 AND 1)"
            " AND (p_hold IS NULL OR p_hold BETWEEN 0 AND 1)"
            " AND (p_hike IS NULL OR p_hike BETWEEN 0 AND 1)",
            name="ck_fomc_probabilities_range",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = _pk()
    meeting_date: Mapped[dt.date] = mapped_column(Date)
    ts: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    p_cut: Mapped[Decimal | None] = mapped_column(Numeric(10, 6))
    p_hold: Mapped[Decimal | None] = mapped_column(Numeric(10, 6))
    p_hike: Mapped[Decimal | None] = mapped_column(Numeric(10, 6))
    implied_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 6))
