"""Baseline schema slice: ref reference data and auth audit.

Creates schemas ``ref`` and ``auth`` with the entities from
docs/spec/03-data-model.md: currencies, exchanges, instruments,
instrument_identifiers, option_contracts, bond_terms, fx_pairs,
instrument_locations, and auth.audit_events.

Money and prices are NUMERIC. Externally sourced rows carry ``source`` and
``retrieved_at``; ``as_of`` or ``vintage`` is added where the source has one.

Revision ID: 0001
Revises:
Create Date: 2026-12-06

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

REF = "ref"
AUTH = "auth"

INSTRUMENT_KINDS = ("equity", "etf", "option", "bond", "fx_pair", "cash")
IDENTIFIER_SCHEMES = ("ticker", "cik", "figi", "isin", "cusip", "occ", "yahoo")
LOCATION_KINDS = ("hq_sec", "manual")
CLIENT_CLASSES = ("lan", "token", "cf_access")


def _in(column: str, values: tuple[str, ...]) -> str:
    quoted = ", ".join(f"'{v}'" for v in values)
    return f"{column} IN ({quoted})"


def _provenance(vintage: bool = False) -> list[sa.Column]:
    cols = [
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column(
            "retrieved_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    ]
    if vintage:
        cols.append(sa.Column("as_of", sa.Date(), nullable=True))
    return cols


def upgrade() -> None:
    op.execute(f"CREATE SCHEMA IF NOT EXISTS {REF}")
    op.execute(f"CREATE SCHEMA IF NOT EXISTS {AUTH}")

    op.create_table(
        "currencies",
        sa.Column("code", sa.CHAR(3), primary_key=True),  # ISO 4217
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("minor_units", sa.SmallInteger(), nullable=False),
        *_provenance(),
        schema=REF,
    )

    op.create_table(
        "exchanges",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("mic", sa.String(4), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("timezone", sa.Text(), nullable=False),
        sa.Column("calendar_id", sa.Text(), nullable=False),
        sa.UniqueConstraint("mic", name="uq_exchanges_mic"),
        *_provenance(),
        schema=REF,
    )

    op.create_table(
        "instruments",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("display_symbol", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column(
            "native_currency",
            sa.CHAR(3),
            sa.ForeignKey(f"{REF}.currencies.code"),
            nullable=False,
        ),
        sa.Column(
            "exchange_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{REF}.exchanges.id"),
            nullable=True,
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.CheckConstraint(_in("kind", INSTRUMENT_KINDS), name="ck_instruments_kind"),
        *_provenance(),
        schema=REF,
    )
    op.create_index(
        "ix_ref_instruments_display_symbol",
        "instruments",
        ["display_symbol"],
        schema=REF,
    )

    op.create_table(
        "instrument_identifiers",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column(
            "instrument_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{REF}.instruments.id"),
            nullable=False,
        ),
        sa.Column("scheme", sa.Text(), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("valid_to", sa.Date(), nullable=True),
        sa.CheckConstraint(
            _in("scheme", IDENTIFIER_SCHEMES), name="ck_instrument_identifiers_scheme"
        ),
        sa.UniqueConstraint(
            "instrument_id",
            "scheme",
            "value",
            "valid_from",
            name="uq_identifier_validity",
        ),
        *_provenance(),
        schema=REF,
    )
    op.create_index(
        "ix_ref_instrument_identifiers_scheme_value",
        "instrument_identifiers",
        ["scheme", "value"],
        schema=REF,
    )

    op.create_table(
        "option_contracts",
        sa.Column(
            "instrument_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{REF}.instruments.id"),
            primary_key=True,
        ),
        sa.Column(
            "underlying_instrument_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{REF}.instruments.id"),
            nullable=False,
        ),
        sa.Column("right", sa.CHAR(1), nullable=False),
        sa.Column("strike", sa.Numeric(20, 8), nullable=False),
        sa.Column("expiry", sa.Date(), nullable=False),
        sa.Column("style", sa.Text(), nullable=False),
        sa.Column("multiplier", sa.Integer(), nullable=False, server_default="100"),
        sa.Column(
            "multiplier_basis",
            sa.Text(),
            nullable=False,
            server_default="convention",
        ),
        sa.Column("deliverable", sa.Text(), nullable=True),
        # "right" is a reserved word in Postgres and must be quoted.
        sa.CheckConstraint(
            _in('"right"', ("C", "P")), name="ck_option_contracts_right"
        ),
        sa.CheckConstraint(
            _in("style", ("American", "European")), name="ck_option_contracts_style"
        ),
        sa.CheckConstraint("strike > 0", name="ck_option_contracts_strike_positive"),
        sa.CheckConstraint("multiplier > 0", name="ck_option_contracts_multiplier"),
        *_provenance(),
        schema=REF,
    )

    op.create_table(
        "bond_terms",
        sa.Column(
            "instrument_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{REF}.instruments.id"),
            primary_key=True,
        ),
        sa.Column("issuer", sa.Text(), nullable=False),
        sa.Column("coupon_rate", sa.Numeric(12, 8), nullable=False),
        sa.Column("coupon_frequency", sa.SmallInteger(), nullable=False),
        sa.Column("day_count", sa.Text(), nullable=False),
        sa.Column("issue_date", sa.Date(), nullable=False),
        sa.Column("maturity_date", sa.Date(), nullable=False),
        sa.Column("face", sa.Numeric(20, 4), nullable=False),
        sa.Column(
            "currency",
            sa.CHAR(3),
            sa.ForeignKey(f"{REF}.currencies.code"),
            nullable=False,
        ),
        sa.Column("callable", sa.Boolean(), nullable=False, server_default=sa.false()),
        # Used only when the D9 credit-spread flag is on; ships unused.
        sa.Column("credit_spread", sa.Numeric(12, 8), nullable=True),
        sa.CheckConstraint("maturity_date > issue_date", name="ck_bond_terms_dates"),
        sa.CheckConstraint("face > 0", name="ck_bond_terms_face"),
        *_provenance(),
        schema=REF,
    )

    op.create_table(
        "fx_pairs",
        sa.Column(
            "instrument_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{REF}.instruments.id"),
            primary_key=True,
        ),
        sa.Column(
            "base_currency",
            sa.CHAR(3),
            sa.ForeignKey(f"{REF}.currencies.code"),
            nullable=False,
        ),
        sa.Column(
            "quote_currency",
            sa.CHAR(3),
            sa.ForeignKey(f"{REF}.currencies.code"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "base_currency <> quote_currency", name="ck_fx_pairs_distinct"
        ),
        sa.UniqueConstraint("base_currency", "quote_currency", name="uq_fx_pairs_pair"),
        *_provenance(),
        schema=REF,
    )

    op.create_table(
        "instrument_locations",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column(
            "instrument_id",
            sa.BigInteger(),
            sa.ForeignKey(f"{REF}.instruments.id"),
            nullable=False,
        ),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("lat", sa.Numeric(9, 6), nullable=True),
        sa.Column("lon", sa.Numeric(9, 6), nullable=True),
        sa.CheckConstraint(
            _in("kind", LOCATION_KINDS), name="ck_instrument_locations_kind"
        ),
        *_provenance(vintage=True),
        schema=REF,
    )

    op.create_table(
        "audit_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column(
            "ts",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("route", sa.Text(), nullable=False),
        sa.Column("client_class", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.CheckConstraint(
            _in("client_class", CLIENT_CLASSES), name="ck_audit_events_client"
        ),
        schema=AUTH,
    )


def downgrade() -> None:
    op.drop_table("audit_events", schema=AUTH)
    op.drop_table("instrument_locations", schema=REF)
    op.drop_table("fx_pairs", schema=REF)
    op.drop_table("bond_terms", schema=REF)
    op.drop_table("option_contracts", schema=REF)
    op.drop_table("instrument_identifiers", schema=REF)
    op.drop_index(
        "ix_ref_instruments_display_symbol", table_name="instruments", schema=REF
    )
    op.drop_table("instruments", schema=REF)
    op.drop_table("exchanges", schema=REF)
    op.drop_table("currencies", schema=REF)
    op.execute(f"DROP SCHEMA IF EXISTS {AUTH}")
    op.execute(f"DROP SCHEMA IF EXISTS {REF}")
