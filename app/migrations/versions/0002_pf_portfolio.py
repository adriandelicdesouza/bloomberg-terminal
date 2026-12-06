"""Schema slice pf: portfolio ledger (issue #70).

Creates schema ``pf`` with the entities from docs/spec/03-data-model.md:
accounts, trades, lots, lot_closures, cash_ledger, corporate_actions,
orders, targets, watchlist, nav_daily, and the view ``pf.positions_v``.

Design notes:

- Money, prices, quantities and FX rates are NUMERIC.
- Lot method (O1, #99) is undecided. ``lots`` holds one row per opening trade
  with its opened_at and open/closed quantities, so FIFO consumption works
  and specific-lot selection works through ``trades.close_lot_id`` (an
  optional lot chosen on a sell or buy-to-cover). Nothing here assumes
  average cost. ``lot_closures`` records each (closing trade, lot) match and
  its realized P&L, so average-cost and FIFO views can both be derived.
- ``trades`` and ``cash_ledger`` are append-only: a trigger rejects UPDATE,
  DELETE and TRUNCATE. Corrections are a reversing row plus a new row linked
  by ``corrects_id``.
- ``pf.positions_v`` derives positions from open lots. Market value and
  unrealised P&L need marks from the ``market`` schema, which does not exist
  yet, so they are added with that slice.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-06

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PF = "pf"
REF = "ref"

TRADE_SIDES = ("buy", "sell", "sell_short", "buy_to_cover")
CLOSING_SIDES = ("sell", "buy_to_cover")
LOT_DIRECTIONS = ("long", "short")
CASH_KINDS = (
    "deposit",
    "withdrawal",
    "trade",
    "fee",
    "dividend",
    "coupon",
    "interest",
    "fx_conversion",
    "option_premium",
    "expiry",
    "assignment",
)
CORPORATE_ACTION_KINDS = (
    "split",
    "cash_dividend",
    "stock_dividend",
    "merger",
    "symbol_change",
)
LEVEL_BASES = ("price", "pct_from_cost")
ORDER_STATUSES = ("active", "tp_hit", "sl_hit", "cancelled")
TARGET_GROUP_KINDS = ("class", "currency", "custom")

APPEND_ONLY_TABLES = ("trades", "cash_ledger")


def _in(column: str, values: tuple[str, ...]) -> str:
    quoted = ", ".join(f"'{v}'" for v in values)
    return f"{column} IN ({quoted})"


def _provenance() -> list[sa.Column]:
    return [
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column(
            "retrieved_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    ]


def _identity_pk() -> sa.Column:
    return sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True)


def upgrade() -> None:
    op.execute(f"CREATE SCHEMA IF NOT EXISTS {PF}")

    op.create_table(
        "accounts",
        _identity_pk(),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column(
            "base_currency",
            sa.CHAR(3),
            sa.ForeignKey(f"{REF}.currencies.code"),
            nullable=False,
            server_default="USD",
        ),
        sa.Column("broker_label", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.UniqueConstraint("name", name="uq_accounts_name"),
        sa.CheckConstraint("base_currency = 'USD'", name="ck_accounts_base_usd"),
        schema=PF,
    )

    op.create_table(
        "trades",
        _identity_pk(),
        sa.Column(
            "account_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{PF}.accounts.id"),
            nullable=False,
        ),
        sa.Column(
            "instrument_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{REF}.instruments.id"),
            nullable=False,
        ),
        sa.Column("side", sa.Text(), nullable=False),
        sa.Column("quantity", sa.Numeric(20, 8), nullable=False),
        sa.Column("price", sa.Numeric(20, 8), nullable=False),
        sa.Column(
            "currency",
            sa.CHAR(3),
            sa.ForeignKey(f"{REF}.currencies.code"),
            nullable=False,
        ),
        sa.Column("fees", sa.Numeric(20, 8), nullable=False, server_default="0"),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("settle_date", sa.Date(), nullable=True),
        # Rate used to convert to USD and where it came from. Not needed for USD.
        sa.Column("fx_to_usd", sa.Numeric(20, 10), nullable=True),
        sa.Column("fx_source", sa.Text(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        # Optional specific-lot selection on a closing trade (O1 lot method).
        # Added after lots exists, below.
        sa.Column(
            "corrects_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{PF}.trades.id"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(_in("side", TRADE_SIDES), name="ck_trades_side"),
        sa.CheckConstraint("quantity > 0", name="ck_trades_quantity"),
        sa.CheckConstraint("price >= 0", name="ck_trades_price"),
        sa.CheckConstraint("fees >= 0", name="ck_trades_fees"),
        sa.CheckConstraint(
            "settle_date IS NULL OR settle_date >= trade_date",
            name="ck_trades_settle_after_trade",
        ),
        sa.CheckConstraint(
            "currency = 'USD' OR (fx_to_usd IS NOT NULL AND fx_source IS NOT NULL)",
            name="ck_trades_fx_provenance",
        ),
        sa.CheckConstraint(
            "corrects_id IS NULL OR corrects_id <> id", name="ck_trades_not_self"
        ),
        schema=PF,
    )
    op.create_index(
        "ix_pf_trades_account_instrument",
        "trades",
        ["account_id", "instrument_id"],
        schema=PF,
    )

    op.create_table(
        "lots",
        _identity_pk(),
        sa.Column(
            "account_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{PF}.accounts.id"),
            nullable=False,
        ),
        sa.Column(
            "instrument_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{REF}.instruments.id"),
            nullable=False,
        ),
        sa.Column("direction", sa.Text(), nullable=False),
        sa.Column(
            "opening_trade_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{PF}.trades.id"),
            nullable=False,
        ),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("open_quantity", sa.Numeric(20, 8), nullable=False),
        sa.Column(
            "closed_quantity", sa.Numeric(20, 8), nullable=False, server_default="0"
        ),
        sa.Column(
            "currency",
            sa.CHAR(3),
            sa.ForeignKey(f"{REF}.currencies.code"),
            nullable=False,
        ),
        sa.Column("cost_per_unit", sa.Numeric(20, 8), nullable=False),
        sa.Column("cost_per_unit_usd", sa.Numeric(20, 8), nullable=False),
        sa.UniqueConstraint("opening_trade_id", name="uq_lots_opening_trade"),
        sa.CheckConstraint(_in("direction", LOT_DIRECTIONS), name="ck_lots_direction"),
        sa.CheckConstraint("open_quantity > 0", name="ck_lots_open_quantity"),
        sa.CheckConstraint(
            "closed_quantity >= 0 AND closed_quantity <= open_quantity",
            name="ck_lots_closed_quantity",
        ),
        sa.CheckConstraint("cost_per_unit >= 0", name="ck_lots_cost"),
        sa.CheckConstraint("cost_per_unit_usd >= 0", name="ck_lots_cost_usd"),
        schema=PF,
    )
    # FIFO consumption order: oldest open lot first.
    op.create_index(
        "ix_pf_lots_fifo",
        "lots",
        ["account_id", "instrument_id", "direction", "opened_at", "id"],
        schema=PF,
    )

    # Circular reference: trades may name the lot a closing trade consumes.
    op.add_column(
        "trades",
        sa.Column("close_lot_id", sa.BigInteger(), nullable=True),
        schema=PF,
    )
    op.create_foreign_key(
        "fk_pf_trades_close_lot_id",
        "trades",
        "lots",
        ["close_lot_id"],
        ["id"],
        source_schema=PF,
        referent_schema=PF,
    )
    op.create_check_constraint(
        "ck_trades_close_lot_closing_side",
        "trades",
        f"close_lot_id IS NULL OR {_in('side', CLOSING_SIDES)}",
        schema=PF,
    )

    op.create_table(
        "lot_closures",
        _identity_pk(),
        sa.Column(
            "closing_trade_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{PF}.trades.id"),
            nullable=False,
        ),
        sa.Column(
            "lot_id", sa.BigInteger(), sa.ForeignKey(f"{PF}.lots.id"), nullable=False
        ),
        sa.Column("quantity", sa.Numeric(20, 8), nullable=False),
        sa.Column("realized_pnl", sa.Numeric(24, 8), nullable=False),
        sa.Column("realized_pnl_usd", sa.Numeric(24, 8), nullable=False),
        sa.UniqueConstraint(
            "closing_trade_id", "lot_id", name="uq_lot_closures_trade_lot"
        ),
        sa.CheckConstraint("quantity > 0", name="ck_lot_closures_quantity"),
        schema=PF,
    )

    op.create_table(
        "corporate_actions",
        _identity_pk(),
        sa.Column(
            "instrument_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{REF}.instruments.id"),
            nullable=False,
        ),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("ex_date", sa.Date(), nullable=False),
        sa.Column("pay_date", sa.Date(), nullable=True),
        sa.Column("ratio", sa.Numeric(20, 10), nullable=True),
        sa.Column("amount", sa.Numeric(20, 8), nullable=True),
        sa.Column(
            "currency",
            sa.CHAR(3),
            sa.ForeignKey(f"{REF}.currencies.code"),
            nullable=True,
        ),
        *_provenance(),
        sa.UniqueConstraint(
            "instrument_id", "kind", "ex_date", name="uq_corporate_actions_event"
        ),
        sa.CheckConstraint(
            _in("kind", CORPORATE_ACTION_KINDS), name="ck_corporate_actions_kind"
        ),
        sa.CheckConstraint(
            "kind NOT IN ('split', 'stock_dividend') OR ratio IS NOT NULL",
            name="ck_corporate_actions_ratio",
        ),
        sa.CheckConstraint(
            "kind <> 'cash_dividend' OR (amount IS NOT NULL AND currency IS NOT NULL)",
            name="ck_corporate_actions_cash",
        ),
        schema=PF,
    )

    op.create_table(
        "cash_ledger",
        _identity_pk(),
        sa.Column(
            "account_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{PF}.accounts.id"),
            nullable=False,
        ),
        sa.Column(
            "currency",
            sa.CHAR(3),
            sa.ForeignKey(f"{REF}.currencies.code"),
            nullable=False,
        ),
        sa.Column("amount", sa.Numeric(24, 8), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column(
            "trade_id", sa.BigInteger(), sa.ForeignKey(f"{PF}.trades.id"), nullable=True
        ),
        sa.Column(
            "corporate_action_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{PF}.corporate_actions.id"),
            nullable=True,
        ),
        sa.Column("entry_date", sa.Date(), nullable=False),
        sa.Column(
            "corrects_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{PF}.cash_ledger.id"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("amount <> 0", name="ck_cash_ledger_amount"),
        sa.CheckConstraint(_in("kind", CASH_KINDS), name="ck_cash_ledger_kind"),
        sa.CheckConstraint(
            "corrects_id IS NULL OR corrects_id <> id", name="ck_cash_ledger_not_self"
        ),
        schema=PF,
    )
    op.create_index(
        "ix_pf_cash_ledger_account_currency",
        "cash_ledger",
        ["account_id", "currency"],
        schema=PF,
    )

    op.create_table(
        "orders",
        _identity_pk(),
        sa.Column(
            "account_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{PF}.accounts.id"),
            nullable=False,
        ),
        sa.Column(
            "instrument_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{REF}.instruments.id"),
            nullable=False,
        ),
        sa.Column(
            "lot_id", sa.BigInteger(), sa.ForeignKey(f"{PF}.lots.id"), nullable=True
        ),
        sa.Column("take_profit", sa.Numeric(20, 8), nullable=True),
        sa.Column("stop_loss", sa.Numeric(20, 8), nullable=True),
        # pct_from_cost levels are stored as a fraction, e.g. 0.15 for +15%.
        sa.Column("level_basis", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="active"),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            _in("level_basis", LEVEL_BASES), name="ck_orders_level_basis"
        ),
        sa.CheckConstraint(_in("status", ORDER_STATUSES), name="ck_orders_status"),
        sa.CheckConstraint(
            "take_profit IS NOT NULL OR stop_loss IS NOT NULL",
            name="ck_orders_has_level",
        ),
        sa.CheckConstraint(
            "(take_profit IS NULL OR take_profit > 0) "
            "AND (stop_loss IS NULL OR stop_loss > 0)",
            name="ck_orders_levels_positive",
        ),
        schema=PF,
    )

    op.create_table(
        "targets",
        _identity_pk(),
        sa.Column(
            "account_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{PF}.accounts.id"),
            nullable=True,
        ),
        sa.Column("group_kind", sa.Text(), nullable=False),
        sa.Column("group_key", sa.Text(), nullable=False),
        sa.Column("target_weight", sa.Numeric(9, 6), nullable=False),
        sa.UniqueConstraint(
            "account_id",
            "group_kind",
            "group_key",
            name="uq_targets_group",
            postgresql_nulls_not_distinct=True,
        ),
        sa.CheckConstraint(
            _in("group_kind", TARGET_GROUP_KINDS), name="ck_targets_group_kind"
        ),
        sa.CheckConstraint(
            "target_weight >= 0 AND target_weight <= 1", name="ck_targets_weight"
        ),
        schema=PF,
    )

    op.create_table(
        "watchlist",
        sa.Column(
            "instrument_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{REF}.instruments.id"),
            primary_key=True,
        ),
        sa.Column(
            "added_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "tags",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
        schema=PF,
    )

    # Written by the nightly job; NAV here is a stored snapshot, not a
    # recomputation from today's prices.
    op.create_table(
        "nav_daily",
        sa.Column(
            "account_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{PF}.accounts.id"),
            primary_key=True,
        ),
        sa.Column("as_of_date", sa.Date(), primary_key=True),
        sa.Column("nav_usd", sa.Numeric(24, 4), nullable=False),
        sa.Column(
            "cash_by_currency",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("day_pnl_usd", sa.Numeric(24, 4), nullable=False),
        sa.Column("total_pnl_usd", sa.Numeric(24, 4), nullable=False),
        sa.Column(
            "written_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        schema=PF,
    )

    # Positions are derived from open lots. Averages are computed over the
    # remaining lot quantities, never stored. Realized P&L per lot lives in
    # lot_closures, so FIFO and average-cost views can both be derived.
    op.execute(
        f"""
        CREATE VIEW {PF}.positions_v AS
        SELECT
            l.account_id,
            l.instrument_id,
            l.direction,
            l.currency,
            SUM(l.open_quantity - l.closed_quantity) AS quantity,
            SUM((l.open_quantity - l.closed_quantity) * l.cost_per_unit) AS open_cost,
            SUM((l.open_quantity - l.closed_quantity) * l.cost_per_unit_usd)
                AS open_cost_usd,
            SUM((l.open_quantity - l.closed_quantity) * l.cost_per_unit)
                / NULLIF(SUM(l.open_quantity - l.closed_quantity), 0) AS avg_cost,
            SUM((l.open_quantity - l.closed_quantity) * l.cost_per_unit_usd)
                / NULLIF(SUM(l.open_quantity - l.closed_quantity), 0) AS avg_cost_usd
        FROM {PF}.lots AS l
        WHERE l.closed_quantity < l.open_quantity
        GROUP BY l.account_id, l.instrument_id, l.direction, l.currency
        """
    )

    # Append-only enforcement: trades and cash rows are never edited or removed.
    op.execute(
        f"""
        CREATE FUNCTION {PF}.reject_mutation() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION
                '%.% is append-only: record a correction row with corrects_id',
                TG_TABLE_SCHEMA, TG_TABLE_NAME
                USING ERRCODE = 'restrict_violation';
        END;
        $$
        """
    )
    for table in APPEND_ONLY_TABLES:
        op.execute(
            f"CREATE TRIGGER {table}_append_only "
            f"BEFORE UPDATE OR DELETE ON {PF}.{table} "
            f"FOR EACH ROW EXECUTE FUNCTION {PF}.reject_mutation()"
        )
        op.execute(
            f"CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {PF}.{table} "
            f"FOR EACH STATEMENT EXECUTE FUNCTION {PF}.reject_mutation()"
        )


def downgrade() -> None:
    for table in APPEND_ONLY_TABLES:
        op.execute(f"DROP TRIGGER IF EXISTS {table}_no_truncate ON {PF}.{table}")
        op.execute(f"DROP TRIGGER IF EXISTS {table}_append_only ON {PF}.{table}")
    op.execute(f"DROP FUNCTION IF EXISTS {PF}.reject_mutation()")
    op.execute(f"DROP VIEW IF EXISTS {PF}.positions_v")

    op.drop_table("nav_daily", schema=PF)
    op.drop_table("watchlist", schema=PF)
    op.drop_table("targets", schema=PF)
    op.drop_table("orders", schema=PF)
    op.drop_index(
        "ix_pf_cash_ledger_account_currency", table_name="cash_ledger", schema=PF
    )
    op.drop_table("cash_ledger", schema=PF)
    op.drop_table("corporate_actions", schema=PF)
    op.drop_table("lot_closures", schema=PF)
    op.drop_constraint(
        "fk_pf_trades_close_lot_id", "trades", schema=PF, type_="foreignkey"
    )
    op.drop_constraint(
        "ck_trades_close_lot_closing_side", "trades", schema=PF, type_="check"
    )
    op.drop_column("trades", "close_lot_id", schema=PF)
    op.drop_index("ix_pf_lots_fifo", table_name="lots", schema=PF)
    op.drop_table("lots", schema=PF)
    op.drop_index("ix_pf_trades_account_instrument", table_name="trades", schema=PF)
    op.drop_table("trades", schema=PF)
    op.drop_table("accounts", schema=PF)
    op.execute(f"DROP SCHEMA IF EXISTS {PF}")
