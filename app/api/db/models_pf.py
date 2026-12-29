"""ORM models for schema ``pf`` (portfolio ledger).

Table definitions mirror app/migrations/versions/0002_pf_portfolio.py. Alembic
remains the source of truth for DDL; these models are for typed access.

``pf.positions_v`` is a view and is not mapped here. ``trades`` and
``cash_ledger`` are append-only (a trigger rejects UPDATE, DELETE and TRUNCATE).
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Numeric,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.api.db.base import Base

SCHEMA = "pf"


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        UniqueConstraint("name", name="uq_accounts_name"),
        CheckConstraint("base_currency = 'USD'", name="ck_accounts_base_usd"),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    base_currency: Mapped[str] = mapped_column(
        CHAR(3), ForeignKey("ref.currencies.code"), server_default="USD"
    )
    broker_label: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))


class Trade(Base):
    __tablename__ = "trades"
    __table_args__ = (
        Index("ix_pf_trades_account_instrument", "account_id", "instrument_id"),
        CheckConstraint(
            "side IN ('buy', 'sell', 'sell_short', 'buy_to_cover')",
            name="ck_trades_side",
        ),
        CheckConstraint("quantity > 0", name="ck_trades_quantity"),
        CheckConstraint("price >= 0", name="ck_trades_price"),
        CheckConstraint("fees >= 0", name="ck_trades_fees"),
        CheckConstraint(
            "settle_date IS NULL OR settle_date >= trade_date",
            name="ck_trades_settle_after_trade",
        ),
        CheckConstraint(
            "currency = 'USD' OR (fx_to_usd IS NOT NULL AND fx_source IS NOT NULL)",
            name="ck_trades_fx_provenance",
        ),
        CheckConstraint(
            "corrects_id IS NULL OR corrects_id <> id", name="ck_trades_not_self"
        ),
        CheckConstraint(
            "close_lot_id IS NULL OR side IN ('sell', 'buy_to_cover')",
            name="ck_trades_close_lot_closing_side",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    account_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey(f"{SCHEMA}.accounts.id")
    )
    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("ref.instruments.id")
    )
    side: Mapped[str] = mapped_column(Text)
    quantity: Mapped[Decimal] = mapped_column(Numeric(20, 8))
    price: Mapped[Decimal] = mapped_column(Numeric(20, 8))
    currency: Mapped[str] = mapped_column(CHAR(3), ForeignKey("ref.currencies.code"))
    fees: Mapped[Decimal] = mapped_column(Numeric(20, 8), server_default=text("0"))
    trade_date: Mapped[dt.date] = mapped_column(Date)
    settle_date: Mapped[dt.date | None] = mapped_column(Date)
    fx_to_usd: Mapped[Decimal | None] = mapped_column(Numeric(20, 10))
    fx_source: Mapped[str | None] = mapped_column(Text)
    note: Mapped[str | None] = mapped_column(Text)
    corrects_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey(f"{SCHEMA}.trades.id")
    )
    close_lot_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey(
            f"{SCHEMA}.lots.id", use_alter=True, name="fk_pf_trades_close_lot_id"
        ),
    )
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Lot(Base):
    __tablename__ = "lots"
    __table_args__ = (
        Index(
            "ix_pf_lots_fifo",
            "account_id",
            "instrument_id",
            "direction",
            "opened_at",
            "id",
        ),
        UniqueConstraint("opening_trade_id", name="uq_lots_opening_trade"),
        CheckConstraint("direction IN ('long', 'short')", name="ck_lots_direction"),
        CheckConstraint("open_quantity > 0", name="ck_lots_open_quantity"),
        CheckConstraint(
            "closed_quantity >= 0 AND closed_quantity <= open_quantity",
            name="ck_lots_closed_quantity",
        ),
        CheckConstraint("cost_per_unit >= 0", name="ck_lots_cost"),
        CheckConstraint("cost_per_unit_usd >= 0", name="ck_lots_cost_usd"),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    account_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey(f"{SCHEMA}.accounts.id")
    )
    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("ref.instruments.id")
    )
    direction: Mapped[str] = mapped_column(Text)
    opening_trade_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey(f"{SCHEMA}.trades.id")
    )
    opened_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    open_quantity: Mapped[Decimal] = mapped_column(Numeric(20, 8))
    closed_quantity: Mapped[Decimal] = mapped_column(
        Numeric(20, 8), server_default=text("0")
    )
    currency: Mapped[str] = mapped_column(CHAR(3), ForeignKey("ref.currencies.code"))
    cost_per_unit: Mapped[Decimal] = mapped_column(Numeric(20, 8))
    cost_per_unit_usd: Mapped[Decimal] = mapped_column(Numeric(20, 8))


class LotClosure(Base):
    __tablename__ = "lot_closures"
    __table_args__ = (
        UniqueConstraint(
            "closing_trade_id", "lot_id", name="uq_lot_closures_trade_lot"
        ),
        CheckConstraint("quantity > 0", name="ck_lot_closures_quantity"),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    closing_trade_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey(f"{SCHEMA}.trades.id")
    )
    lot_id: Mapped[int] = mapped_column(BigInteger, ForeignKey(f"{SCHEMA}.lots.id"))
    quantity: Mapped[Decimal] = mapped_column(Numeric(20, 8))
    realized_pnl: Mapped[Decimal] = mapped_column(Numeric(24, 8))
    realized_pnl_usd: Mapped[Decimal] = mapped_column(Numeric(24, 8))


class CorporateAction(Base):
    __tablename__ = "corporate_actions"
    __table_args__ = (
        UniqueConstraint(
            "instrument_id", "kind", "ex_date", name="uq_corporate_actions_event"
        ),
        CheckConstraint(
            "kind IN ("
            "'split', 'cash_dividend', 'stock_dividend', 'merger', 'symbol_change', "
            "'return_of_capital'"
            ")",
            name="ck_corporate_actions_kind",
        ),
        CheckConstraint(
            "kind NOT IN ('split', 'stock_dividend') OR ratio IS NOT NULL",
            name="ck_corporate_actions_ratio",
        ),
        CheckConstraint(
            "kind <> 'cash_dividend' OR (amount IS NOT NULL AND currency IS NOT NULL)",
            name="ck_corporate_actions_cash",
        ),
        CheckConstraint(
            "kind <> 'return_of_capital' OR "
            "(amount IS NOT NULL AND currency IS NOT NULL "
            "AND (currency = 'USD' OR fx_to_usd IS NOT NULL))",
            name="ck_corporate_actions_roc",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("ref.instruments.id")
    )
    kind: Mapped[str] = mapped_column(Text)
    ex_date: Mapped[dt.date] = mapped_column(Date)
    pay_date: Mapped[dt.date | None] = mapped_column(Date)
    ratio: Mapped[Decimal | None] = mapped_column(Numeric(20, 10))
    amount: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    currency: Mapped[str | None] = mapped_column(
        CHAR(3), ForeignKey("ref.currencies.code")
    )
    fx_to_usd: Mapped[Decimal | None] = mapped_column(Numeric(20, 10))
    source: Mapped[str] = mapped_column(Text)
    retrieved_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class CashLedgerEntry(Base):
    __tablename__ = "cash_ledger"
    __table_args__ = (
        Index("ix_pf_cash_ledger_account_currency", "account_id", "currency"),
        CheckConstraint("amount <> 0", name="ck_cash_ledger_amount"),
        CheckConstraint(
            "kind IN ('deposit', 'withdrawal', 'trade', 'fee', 'dividend', 'coupon', "
            "'interest', 'fx_conversion', 'option_premium', 'expiry', 'assignment')",
            name="ck_cash_ledger_kind",
        ),
        CheckConstraint(
            "corrects_id IS NULL OR corrects_id <> id", name="ck_cash_ledger_not_self"
        ),
        CheckConstraint("fx_to_usd IS NULL OR fx_to_usd > 0", name="ck_cash_ledger_fx"),
        CheckConstraint(
            "currency <> 'USD' OR fx_to_usd IS NULL OR fx_to_usd = 1",
            name="ck_cash_ledger_fx_usd",
        ),
        CheckConstraint(
            "currency = 'USD' OR fx_to_usd IS NOT NULL",
            name="ck_cash_ledger_fx_required",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    account_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey(f"{SCHEMA}.accounts.id")
    )
    currency: Mapped[str] = mapped_column(CHAR(3), ForeignKey("ref.currencies.code"))
    amount: Mapped[Decimal] = mapped_column(Numeric(24, 8))
    kind: Mapped[str] = mapped_column(Text)
    trade_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey(f"{SCHEMA}.trades.id")
    )
    corporate_action_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey(f"{SCHEMA}.corporate_actions.id")
    )
    entry_date: Mapped[dt.date] = mapped_column(Date)
    corrects_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey(f"{SCHEMA}.cash_ledger.id")
    )
    # NULL = rate not recorded (rows written before migration 0007). USD rows carry 1.
    fx_to_usd: Mapped[Decimal | None] = mapped_column(Numeric(20, 10))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint(
            "level_basis IN ('price', 'pct_from_cost')", name="ck_orders_level_basis"
        ),
        CheckConstraint(
            "status IN ('active', 'tp_hit', 'sl_hit', 'cancelled')",
            name="ck_orders_status",
        ),
        CheckConstraint("direction IN ('long', 'short')", name="ck_orders_direction"),
        CheckConstraint(
            "(take_profit IS NULL) = (tp_price IS NULL) "
            "AND (stop_loss IS NULL) = (sl_price IS NULL)",
            name="ck_orders_resolved_levels",
        ),
        CheckConstraint(
            "(tp_price IS NULL OR tp_price > 0) AND (sl_price IS NULL OR sl_price > 0)",
            name="ck_orders_resolved_positive",
        ),
        CheckConstraint(
            "take_profit IS NOT NULL OR stop_loss IS NOT NULL",
            name="ck_orders_has_level",
        ),
        CheckConstraint(
            "(take_profit IS NULL OR take_profit > 0) "
            "AND (stop_loss IS NULL OR stop_loss > 0)",
            name="ck_orders_levels_positive",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    account_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey(f"{SCHEMA}.accounts.id")
    )
    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("ref.instruments.id")
    )
    lot_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey(f"{SCHEMA}.lots.id")
    )
    direction: Mapped[str] = mapped_column(Text)
    # Entered values: a price, or a percentage (15 means +15%) for pct_from_cost.
    take_profit: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    stop_loss: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    level_basis: Mapped[str] = mapped_column(Text)
    # Resolved absolute trigger prices, kept on the order.
    tp_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    sl_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    status: Mapped[str] = mapped_column(Text, server_default="active")
    last_checked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class OptionEvent(Base):
    """Option expiry, assignment or exercise. Append-only (trigger, migration 0007)."""

    __tablename__ = "option_events"
    __table_args__ = (
        Index(
            "ix_pf_option_events_account_option", "account_id", "option_instrument_id"
        ),
        CheckConstraint(
            "event_kind IN ('expire', 'assign', 'exercise')",
            name="ck_option_events_kind",
        ),
        CheckConstraint(
            "(event_kind = 'expire' AND underlying_instrument_id IS NULL "
            "AND option_right IS NULL AND strike IS NULL) "
            "OR (event_kind <> 'expire' AND underlying_instrument_id IS NOT NULL "
            "AND option_right IS NOT NULL AND strike IS NOT NULL)",
            name="ck_option_events_shape",
        ),
        CheckConstraint(
            "option_right IN ('call', 'put') OR option_right IS NULL",
            name="ck_option_events_right",
        ),
        CheckConstraint("quantity > 0", name="ck_option_events_quantity"),
        CheckConstraint("multiplier > 0", name="ck_option_events_multiplier"),
        CheckConstraint("strike IS NULL OR strike > 0", name="ck_option_events_strike"),
        CheckConstraint(
            "currency = 'USD' OR (fx_to_usd IS NOT NULL AND fx_to_usd > 0)",
            name="ck_option_events_fx",
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    account_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey(f"{SCHEMA}.accounts.id")
    )
    option_instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("ref.instruments.id")
    )
    underlying_instrument_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("ref.instruments.id")
    )
    event_kind: Mapped[str] = mapped_column(Text)
    option_right: Mapped[str | None] = mapped_column(Text)
    strike: Mapped[Decimal | None] = mapped_column(Numeric(20, 8))
    quantity: Mapped[Decimal] = mapped_column(Numeric(20, 8))
    multiplier: Mapped[Decimal] = mapped_column(Numeric(20, 8))
    currency: Mapped[str] = mapped_column(CHAR(3), ForeignKey("ref.currencies.code"))
    fx_to_usd: Mapped[Decimal | None] = mapped_column(Numeric(20, 10))
    event_date: Mapped[dt.date] = mapped_column(Date)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Target(Base):
    __tablename__ = "targets"
    __table_args__ = (
        UniqueConstraint(
            "account_id",
            "group_kind",
            "group_key",
            name="uq_targets_group",
            postgresql_nulls_not_distinct=True,
        ),
        CheckConstraint(
            "group_kind IN ('class', 'currency', 'custom')",
            name="ck_targets_group_kind",
        ),
        CheckConstraint(
            "target_weight >= 0 AND target_weight <= 1", name="ck_targets_weight"
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    account_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey(f"{SCHEMA}.accounts.id")
    )
    group_kind: Mapped[str] = mapped_column(Text)
    group_key: Mapped[str] = mapped_column(Text)
    target_weight: Mapped[Decimal] = mapped_column(Numeric(9, 6))


class WatchlistItem(Base):
    __tablename__ = "watchlist"
    __table_args__ = {"schema": SCHEMA}

    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("ref.instruments.id"), primary_key=True
    )
    added_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    note: Mapped[str | None] = mapped_column(Text)
    tags: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'"))


class NavDaily(Base):
    __tablename__ = "nav_daily"
    __table_args__ = {"schema": SCHEMA}

    account_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey(f"{SCHEMA}.accounts.id"), primary_key=True
    )
    as_of_date: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    nav_usd: Mapped[Decimal] = mapped_column(Numeric(24, 4))
    cash_by_currency: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb")
    )
    day_pnl_usd: Mapped[Decimal] = mapped_column(Numeric(24, 4))
    total_pnl_usd: Mapped[Decimal] = mapped_column(Numeric(24, 4))
    written_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class IntegrityLog(Base):
    """Append-only log of trade changes (migration 0021).

    A trigger refuses UPDATE and DELETE.
    """

    __tablename__ = "integrity_log"
    __table_args__ = (
        Index("ix_pf_integrity_log_entity", "entity", "entity_id"),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    logged_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    actor: Mapped[str] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text)
    entity: Mapped[str] = mapped_column(Text)
    entity_id: Mapped[int | None] = mapped_column(BigInteger)
    before_value: Mapped[Any | None] = mapped_column(JSONB)
    after_value: Mapped[Any | None] = mapped_column(JSONB)
    reason: Mapped[str | None] = mapped_column(Text)


class RebalanceRun(Base):
    """Append-only log of optimiser runs (migration 0027).

    Triggers refuse UPDATE, DELETE and TRUNCATE. A correction is a new run.
    """

    __tablename__ = "rebalance_runs"
    __table_args__ = ({"schema": SCHEMA},)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("pf.accounts.id"))
    run_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    as_of_date: Mapped[dt.date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(Text)
    input_hash: Mapped[str] = mapped_column(CHAR(64))
    inputs: Mapped[Any] = mapped_column(JSONB)
    result: Mapped[Any] = mapped_column(JSONB)
