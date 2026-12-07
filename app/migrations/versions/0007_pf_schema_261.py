"""Schema slice pf, additions for issue #261.

- ``pf.option_events``: option expiry, assignment and exercise. These do not
  fit ``pf.trades`` (which holds the user's trades and stays append-only with
  no new side values), and an assignment needs the underlying, right and
  strike that a closing trade row cannot carry. The table is append-only like
  ``trades`` and ``cash_ledger``. The ledger replays each row as an ``Expire``
  or ``Assign`` event, and ``pf.positions_v`` is unchanged because it reads
  lots only.
- ``pf.orders``: direction, the resolved absolute trigger prices ``tp_price``
  and ``sl_price`` (the entered values stay in ``take_profit`` and
  ``stop_loss``, with ``level_basis`` as the basis). ``pct_from_cost`` values
  are percentages, e.g. 15 for +15%, matching ``portfolio.orders``. The account
  and instrument references already exist as ``account_id`` and
  ``instrument_id``.
- ``pf.corporate_actions``: kind ``return_of_capital``, and ``fx_to_usd`` for
  non-USD distributions (nullable, required for non-USD ROC by a check).
- ``pf.cash_ledger.fx_to_usd``: nullable. NULL means the rate was not recorded
  (rows written before this migration). USD rows carry 1. New non-USD rows
  must carry a rate. The check is NOT VALID so existing rows are not
  re-checked.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-07

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PF = "pf"
REF = "ref"

OPTION_EVENT_KINDS = ("expire", "assign", "exercise")
OPTION_RIGHTS = ("call", "put")
ORDER_DIRECTIONS = ("long", "short")
CORPORATE_ACTION_KINDS = (
    "split",
    "cash_dividend",
    "stock_dividend",
    "merger",
    "symbol_change",
    "return_of_capital",
)
APPEND_ONLY_TABLES = ("option_events",)


def _add_check(table: str, name: str, expr: str) -> None:
    """Add a CHECK with the exact name. Raw SQL avoids the metadata naming prefix."""
    op.execute(f"ALTER TABLE {PF}.{table} ADD CONSTRAINT {name} CHECK ({expr})")


def _drop_check(table: str, name: str) -> None:
    op.execute(f"ALTER TABLE {PF}.{table} DROP CONSTRAINT IF EXISTS {name}")


def _in(column: str, values: tuple[str, ...]) -> str:
    quoted = ", ".join(f"'{v}'" for v in values)
    return f"{column} IN ({quoted})"


def _count(conn: sa.engine.Connection, sql: str) -> int:
    return int(conn.execute(sa.text(sql)).scalar_one())


def upgrade() -> None:
    conn = op.get_bind()

    # --- option events -------------------------------------------------
    op.create_table(
        "option_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column(
            "account_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{PF}.accounts.id"),
            nullable=False,
        ),
        sa.Column(
            "option_instrument_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{REF}.instruments.id"),
            nullable=False,
        ),
        sa.Column(
            "underlying_instrument_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{REF}.instruments.id"),
            nullable=True,
        ),
        sa.Column("event_kind", sa.Text(), nullable=False),
        sa.Column("option_right", sa.Text(), nullable=True),
        sa.Column("strike", sa.Numeric(20, 8), nullable=True),
        # Contracts for the option, as the ledger's Expire and Assign use it.
        sa.Column("quantity", sa.Numeric(20, 8), nullable=False),
        sa.Column("multiplier", sa.Numeric(20, 8), nullable=False),
        sa.Column(
            "currency",
            sa.CHAR(3),
            sa.ForeignKey(f"{REF}.currencies.code"),
            nullable=False,
        ),
        sa.Column("fx_to_usd", sa.Numeric(20, 10), nullable=True),
        sa.Column("event_date", sa.Date(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            _in("event_kind", OPTION_EVENT_KINDS),
            name="ck_option_events_kind",
        ),
        sa.CheckConstraint(
            "(event_kind = 'expire' AND underlying_instrument_id IS NULL "
            "AND option_right IS NULL AND strike IS NULL) "
            "OR (event_kind <> 'expire' AND underlying_instrument_id IS NOT NULL "
            "AND option_right IS NOT NULL AND strike IS NOT NULL)",
            name="ck_option_events_shape",
        ),
        sa.CheckConstraint(
            _in("option_right", OPTION_RIGHTS) + " OR option_right IS NULL",
            name="ck_option_events_right",
        ),
        sa.CheckConstraint("quantity > 0", name="ck_option_events_quantity"),
        sa.CheckConstraint("multiplier > 0", name="ck_option_events_multiplier"),
        sa.CheckConstraint(
            "strike IS NULL OR strike > 0", name="ck_option_events_strike"
        ),
        sa.CheckConstraint(
            "currency = 'USD' OR (fx_to_usd IS NOT NULL AND fx_to_usd > 0)",
            name="ck_option_events_fx",
        ),
        schema=PF,
    )
    op.create_index(
        "ix_pf_option_events_account_option",
        "option_events",
        ["account_id", "option_instrument_id"],
        schema=PF,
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

    # --- orders --------------------------------------------------------
    op.add_column("orders", sa.Column("direction", sa.Text(), nullable=True), schema=PF)
    op.add_column(
        "orders",
        sa.Column("tp_price", sa.Numeric(20, 8), nullable=True),
        schema=PF,
    )
    op.add_column(
        "orders",
        sa.Column("sl_price", sa.Numeric(20, 8), nullable=True),
        schema=PF,
    )
    # Backfill from data that is already stored. Refuse to guess.
    op.execute(
        f"UPDATE {PF}.orders AS o SET direction = l.direction "
        f"FROM {PF}.lots AS l WHERE o.lot_id = l.id AND o.direction IS NULL"
    )
    if _count(conn, f"SELECT count(*) FROM {PF}.orders WHERE direction IS NULL"):
        raise RuntimeError(
            "pf.orders rows without a lot have no direction; set it before upgrading"
        )
    if _count(
        conn, f"SELECT count(*) FROM {PF}.orders WHERE level_basis = 'pct_from_cost'"
    ):
        raise RuntimeError(
            "pf.orders has pct_from_cost rows; their cost basis is not stored, so "
            "resolve them to prices before upgrading"
        )
    op.execute(
        f"UPDATE {PF}.orders SET tp_price = take_profit, sl_price = stop_loss "
        "WHERE level_basis = 'price'"
    )
    op.alter_column("orders", "direction", nullable=False, schema=PF)
    _add_check("orders", "ck_orders_direction", _in("direction", ORDER_DIRECTIONS))
    _add_check(
        "orders",
        "ck_orders_resolved_levels",
        "(take_profit IS NULL) = (tp_price IS NULL) "
        "AND (stop_loss IS NULL) = (sl_price IS NULL)",
    )
    _add_check(
        "orders",
        "ck_orders_resolved_positive",
        "(tp_price IS NULL OR tp_price > 0) AND (sl_price IS NULL OR sl_price > 0)",
    )

    # --- corporate actions ---------------------------------------------
    # 0002 created this check under a doubled name (naming convention), so drop both.
    _drop_check("corporate_actions", "ck_corporate_actions_ck_corporate_actions_kind")
    _drop_check("corporate_actions", "ck_corporate_actions_kind")
    _add_check(
        "corporate_actions",
        "ck_corporate_actions_kind",
        _in("kind", CORPORATE_ACTION_KINDS),
    )
    op.add_column(
        "corporate_actions",
        sa.Column("fx_to_usd", sa.Numeric(20, 10), nullable=True),
        schema=PF,
    )
    _add_check(
        "corporate_actions",
        "ck_corporate_actions_roc",
        "kind <> 'return_of_capital' OR "
        "(amount IS NOT NULL AND currency IS NOT NULL "
        "AND (currency = 'USD' OR fx_to_usd IS NOT NULL))",
    )

    # --- cash ledger ---------------------------------------------------
    op.add_column(
        "cash_ledger",
        sa.Column("fx_to_usd", sa.Numeric(20, 10), nullable=True),
        schema=PF,
    )
    # NOT VALID: applies to rows written from now on. Pre-existing rows keep NULL.
    op.execute(
        f"ALTER TABLE {PF}.cash_ledger ADD CONSTRAINT ck_cash_ledger_fx "
        "CHECK (fx_to_usd IS NULL OR fx_to_usd > 0) NOT VALID"
    )
    op.execute(
        f"ALTER TABLE {PF}.cash_ledger ADD CONSTRAINT ck_cash_ledger_fx_usd "
        "CHECK (currency <> 'USD' OR fx_to_usd IS NULL OR fx_to_usd = 1) NOT VALID"
    )
    op.execute(
        f"ALTER TABLE {PF}.cash_ledger ADD CONSTRAINT ck_cash_ledger_fx_required "
        "CHECK (currency = 'USD' OR fx_to_usd IS NOT NULL) NOT VALID"
    )


def downgrade() -> None:
    op.execute(
        f"ALTER TABLE {PF}.cash_ledger "
        "DROP CONSTRAINT IF EXISTS ck_cash_ledger_fx_required"
    )
    op.execute(
        f"ALTER TABLE {PF}.cash_ledger DROP CONSTRAINT IF EXISTS ck_cash_ledger_fx_usd"
    )
    op.execute(
        f"ALTER TABLE {PF}.cash_ledger DROP CONSTRAINT IF EXISTS ck_cash_ledger_fx"
    )
    op.drop_column("cash_ledger", "fx_to_usd", schema=PF)

    _drop_check("corporate_actions", "ck_corporate_actions_roc")
    op.drop_column("corporate_actions", "fx_to_usd", schema=PF)
    _drop_check("corporate_actions", "ck_corporate_actions_kind")
    _add_check(
        "corporate_actions",
        "ck_corporate_actions_ck_corporate_actions_kind",
        _in(
            "kind",
            (
                "split",
                "cash_dividend",
                "stock_dividend",
                "merger",
                "symbol_change",
            ),
        ),
    )

    _drop_check("orders", "ck_orders_resolved_positive")
    _drop_check("orders", "ck_orders_resolved_levels")
    _drop_check("orders", "ck_orders_direction")
    op.drop_column("orders", "sl_price", schema=PF)
    op.drop_column("orders", "tp_price", schema=PF)
    op.drop_column("orders", "direction", schema=PF)

    for table in APPEND_ONLY_TABLES:
        op.execute(f"DROP TRIGGER IF EXISTS {table}_no_truncate ON {PF}.{table}")
        op.execute(f"DROP TRIGGER IF EXISTS {table}_append_only ON {PF}.{table}")
    op.drop_index(
        "ix_pf_option_events_account_option", table_name="option_events", schema=PF
    )
    op.drop_table("option_events", schema=PF)
