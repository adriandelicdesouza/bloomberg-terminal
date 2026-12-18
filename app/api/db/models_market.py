"""ORM models for schema ``market`` (prices, rates, curves, option and vol data).

Table definitions mirror app/migrations/versions/0003_market_econ.py. Alembic
remains the source of truth for DDL; these models are for typed access.

Money, prices, rates and volumes are ``Numeric`` and map to ``Decimal``.
Every stored value carries ``source`` and ``retrieved_at``.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CHAR,
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Integer,
    Numeric,
    Sequence,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.api.db.base import Base

SCHEMA = "market"


class _Provenance:
    source: Mapped[str] = mapped_column(Text)
    retrieved_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


def _pk() -> Any:
    return mapped_column(BigInteger, Identity(), primary_key=True)


class PriceDaily(_Provenance, Base):
    __tablename__ = "prices_daily"
    __table_args__ = (
        UniqueConstraint("instrument_id", "trade_date", name="uq_prices_daily_key"),
        CheckConstraint("close >= 0", name="ck_prices_daily_close"),
        CheckConstraint(
            "high IS NULL OR low IS NULL OR high >= low", name="ck_prices_daily_hl"
        ),
        CheckConstraint("volume IS NULL OR volume >= 0", name="ck_prices_daily_vol"),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = _pk()
    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("ref.instruments.id")
    )
    trade_date: Mapped[dt.date] = mapped_column(Date)
    open: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    high: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    low: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    close: Mapped[Decimal] = mapped_column(Numeric(20, 8))
    adj_close: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    volume: Mapped[Decimal | None] = mapped_column(Numeric(24, 4))
    currency: Mapped[str] = mapped_column(CHAR(3), ForeignKey("ref.currencies.code"))


class QuoteSnapshot(_Provenance, Base):
    __tablename__ = "quotes_snapshot"
    __table_args__ = (
        UniqueConstraint(
            "instrument_id", "ts", "source", name="uq_quotes_snapshot_key"
        ),
        CheckConstraint(
            "(bid IS NULL OR bid >= 0) AND (ask IS NULL OR ask >= 0)",
            name="ck_quotes_snapshot_nonneg",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = _pk()
    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("ref.instruments.id")
    )
    ts: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    bid: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    ask: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    last: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    bid_size: Mapped[Decimal | None] = mapped_column(Numeric(24, 4))
    ask_size: Mapped[Decimal | None] = mapped_column(Numeric(24, 4))
    venue: Mapped[str | None] = mapped_column(Text)
    currency: Mapped[str] = mapped_column(CHAR(3), ForeignKey("ref.currencies.code"))


class QuoteHistory(Base):
    """Append-only intraday quote history for TP/SL checks (migration 0022)."""

    __tablename__ = "quote_history"
    __table_args__ = (
        UniqueConstraint(
            "instrument_id", "quoted_at", "source", name="uq_market_quote_history"
        ),
        CheckConstraint("last > 0", name="ck_quote_history_last_positive"),
        CheckConstraint(
            "(bid IS NULL OR bid >= 0) AND (ask IS NULL OR ask >= 0)",
            name="ck_quote_history_nonneg",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = mapped_column(
        BigInteger,
        Sequence("quote_history_id_seq", schema=SCHEMA),
        primary_key=True,
    )
    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("ref.instruments.id")
    )
    quoted_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    last: Mapped[Decimal] = mapped_column(Numeric(20, 8))
    bid: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    ask: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    source: Mapped[str] = mapped_column(Text)
    retrieved_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class FxDaily(_Provenance, Base):
    __tablename__ = "fx_daily"
    __table_args__ = (
        UniqueConstraint("base", "quote", "rate_date", name="uq_fx_daily_key"),
        CheckConstraint("rate > 0", name="ck_fx_daily_rate"),
        CheckConstraint("base <> quote", name="ck_fx_daily_distinct"),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = _pk()
    base: Mapped[str] = mapped_column(CHAR(3), ForeignKey("ref.currencies.code"))
    quote: Mapped[str] = mapped_column(CHAR(3), ForeignKey("ref.currencies.code"))
    rate_date: Mapped[dt.date] = mapped_column(Date)
    rate: Mapped[Decimal] = mapped_column(Numeric(20, 10))


class Mark(_Provenance, Base):
    __tablename__ = "marks"
    __table_args__ = (
        UniqueConstraint("instrument_id", "mark_date", "method", name="uq_marks_key"),
        CheckConstraint(
            "method IN ('quote', 'model_bsm', 'model_crr', 'model_bond', 'manual')",
            name="ck_marks_method",
        ),
        CheckConstraint("value >= 0", name="ck_marks_value"),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = _pk()
    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("ref.instruments.id")
    )
    mark_date: Mapped[dt.date] = mapped_column(Date)
    value: Mapped[Decimal] = mapped_column(Numeric(20, 8))
    currency: Mapped[str] = mapped_column(CHAR(3), ForeignKey("ref.currencies.code"))
    method: Mapped[str] = mapped_column(Text)
    quote_acceptance: Mapped[str | None] = mapped_column(Text)
    model_inputs_hash: Mapped[str | None] = mapped_column(Text)
    recorded_by: Mapped[str | None] = mapped_column(Text)


class YieldCurve(_Provenance, Base):
    __tablename__ = "yield_curves"
    __table_args__ = (
        UniqueConstraint(
            "curve_id", "curve_date", "tenor_months", name="uq_yield_curves_key"
        ),
        CheckConstraint("tenor_months > 0", name="ck_yield_curves_tenor"),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = _pk()
    curve_id: Mapped[str] = mapped_column(Text)
    curve_date: Mapped[dt.date] = mapped_column(Date)
    tenor_months: Mapped[int] = mapped_column(Integer)
    rate: Mapped[Decimal] = mapped_column(Numeric(12, 8))
    vintage: Mapped[dt.date | None] = mapped_column(Date)


class OptionChainSnapshot(_Provenance, Base):
    __tablename__ = "option_chain_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "underlying_id", "snapshot_ts", "contract_id", name="uq_option_chain_key"
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = _pk()
    underlying_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("ref.instruments.id")
    )
    snapshot_ts: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    contract_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("ref.option_contracts.instrument_id")
    )
    bid: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    ask: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    last: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    volume: Mapped[Decimal | None] = mapped_column(Numeric(24, 4))
    open_interest: Mapped[Decimal | None] = mapped_column(Numeric(24, 4))
    iv_vendor: Mapped[Decimal | None] = mapped_column(Numeric(12, 8))
    last_trade_time: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    currency: Mapped[str] = mapped_column(CHAR(3), ForeignKey("ref.currencies.code"))


class VolSurface(_Provenance, Base):
    __tablename__ = "vol_surfaces"
    __table_args__ = (
        UniqueConstraint(
            "underlying_id", "as_of_ts", "model", name="uq_vol_surfaces_key"
        ),
        CheckConstraint(
            "model IN ('svi', 'ssvi', 'raw_interp')", name="ck_vol_surfaces_model"
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = _pk()
    underlying_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("ref.instruments.id")
    )
    as_of_ts: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    model: Mapped[str] = mapped_column(Text)
    params: Mapped[dict[str, Any]] = mapped_column(JSONB)
    arbitrage_checks: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    inputs_hash: Mapped[str] = mapped_column(Text)


class VolSurfaceInput(_Provenance, Base):
    __tablename__ = "vol_surface_inputs"
    __table_args__ = (
        UniqueConstraint("surface_id", "expiry", name="uq_vol_surface_inputs_key"),
        CheckConstraint(
            "expiry_years IS NULL OR expiry_years > 0",
            name="ck_vol_surface_inputs_expiry_years",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = _pk()
    surface_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey(f"{SCHEMA}.vol_surfaces.id")
    )
    expiry: Mapped[dt.date] = mapped_column(Date)
    forward: Mapped[Decimal] = mapped_column(Numeric(20, 8))
    strikes: Mapped[list[Decimal]] = mapped_column(ARRAY(Numeric(20, 8)))
    parity_residual: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    rate_curve_date: Mapped[dt.date | None] = mapped_column(Date)
    rate: Mapped[Decimal | None] = mapped_column(Numeric(12, 8))
    dividend_schedule: Mapped[Any | None] = mapped_column(JSONB)
    implied_dividend: Mapped[Decimal | None] = mapped_column(Numeric(12, 8))
    borrow: Mapped[Decimal | None] = mapped_column(Numeric(12, 8))
    expiry_years: Mapped[Decimal | None] = mapped_column(Numeric(12, 8))
    fit_rmse: Mapped[Decimal | None] = mapped_column(Numeric(20, 12))


class VolGridDaily(_Provenance, Base):
    __tablename__ = "vol_grid_daily"
    __table_args__ = (
        UniqueConstraint(
            "underlying_id",
            "grid_date",
            "tenor",
            "delta_bucket",
            name="uq_vol_grid_daily_key",
        ),
        CheckConstraint(
            "delta_bucket IN ('10P', '25P', '50', '25C', '10C')",
            name="ck_vol_grid_daily_bucket",
        ),
        CheckConstraint("iv >= 0", name="ck_vol_grid_daily_iv"),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = _pk()
    underlying_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("ref.instruments.id")
    )
    grid_date: Mapped[dt.date] = mapped_column(Date)
    tenor: Mapped[str] = mapped_column(Text)
    delta_bucket: Mapped[str] = mapped_column(Text)
    iv: Mapped[Decimal] = mapped_column(Numeric(12, 8))


class VolMetricsDaily(_Provenance, Base):
    __tablename__ = "vol_metrics_daily"
    __table_args__ = (
        UniqueConstraint(
            "underlying_id", "metrics_date", name="uq_vol_metrics_daily_key"
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = _pk()
    underlying_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("ref.instruments.id")
    )
    metrics_date: Mapped[dt.date] = mapped_column(Date)
    iv30: Mapped[Decimal | None] = mapped_column(Numeric(12, 8))
    iv90: Mapped[Decimal | None] = mapped_column(Numeric(12, 8))
    hv20: Mapped[Decimal | None] = mapped_column(Numeric(12, 8))
    iv_rank: Mapped[Decimal | None] = mapped_column(Numeric(12, 8))
    iv_percentile: Mapped[Decimal | None] = mapped_column(Numeric(12, 8))
    rr25: Mapped[Decimal | None] = mapped_column(Numeric(12, 8))
    fly25: Mapped[Decimal | None] = mapped_column(Numeric(12, 8))
    term_ratio: Mapped[Decimal | None] = mapped_column(Numeric(12, 8))
    expected_move: Mapped[Any | None] = mapped_column(JSONB)


class IndexConstituent(Base):
    """Constituents of an index (e.g. S&P 500), mirrors migration 0024."""

    __tablename__ = "index_constituent"
    __table_args__ = {"schema": SCHEMA}

    index_name: Mapped[str] = mapped_column(Text, primary_key=True)
    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    yahoo_symbol: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text, server_default="")
    sector: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text)
    fetched_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class QuoteSnapshotCache(Base):
    """Latest quote per symbol for the HEAT cache, mirrors migration 0024."""

    __tablename__ = "quote_snapshot"
    __table_args__ = (
        CheckConstraint("last IS NULL OR last > 0", name="ck_quote_snapshot_last"),
        CheckConstraint(
            "previous_close IS NULL OR previous_close > 0",
            name="ck_quote_snapshot_prev",
        ),
        CheckConstraint(
            "market_cap IS NULL OR market_cap > 0", name="ck_quote_snapshot_cap"
        ),
        {"schema": SCHEMA},
    )

    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    last: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    previous_close: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    market_cap: Mapped[Decimal | None] = mapped_column(Numeric(24, 4))
    currency: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text)
    fetched_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))


class PriceHistoryCache(Base):
    """Latest stored daily closes for the HEAT price cache, mirrors migration 0025."""

    __tablename__ = "price_history_cache"
    __table_args__ = (
        CheckConstraint("close > 0", name="ck_price_history_cache_close"),
        {"schema": SCHEMA},
    )

    symbol: Mapped[str] = mapped_column(Text, primary_key=True)
    trade_date: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    close: Mapped[Decimal] = mapped_column(Numeric(20, 8))
    source: Mapped[str] = mapped_column(Text)
    fetched_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
