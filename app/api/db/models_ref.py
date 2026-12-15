"""ORM models for schema ``ref`` (reference data).

Money and prices are ``Numeric`` (Postgres NUMERIC) and map to ``Decimal``.
Externally sourced rows carry ``source`` and ``retrieved_at``.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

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
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.api.db.base import Base

SCHEMA = "ref"


class _Provenance:
    source: Mapped[str] = mapped_column(Text)
    retrieved_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Currency(_Provenance, Base):
    __tablename__ = "currencies"
    __table_args__ = {"schema": SCHEMA}

    code: Mapped[str] = mapped_column(CHAR(3), primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    minor_units: Mapped[int] = mapped_column(SmallInteger)


class Exchange(_Provenance, Base):
    __tablename__ = "exchanges"
    __table_args__ = (
        UniqueConstraint("mic", name="uq_exchanges_mic"),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    mic: Mapped[str] = mapped_column(String(4))
    name: Mapped[str] = mapped_column(Text)
    timezone: Mapped[str] = mapped_column(Text)
    calendar_id: Mapped[str] = mapped_column(Text)


class Instrument(_Provenance, Base):
    __tablename__ = "instruments"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('equity', 'etf', 'option', 'bond', 'fx_pair', 'cash', "
            "'index', 'crypto')",
            name="ck_instruments_kind",
        ),
        Index("ix_ref_instruments_display_symbol", "display_symbol"),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    kind: Mapped[str] = mapped_column(Text)
    display_symbol: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    native_currency: Mapped[str] = mapped_column(
        CHAR(3), ForeignKey(f"{SCHEMA}.currencies.code")
    )
    exchange_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey(f"{SCHEMA}.exchanges.id")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))


class InstrumentIdentifier(_Provenance, Base):
    __tablename__ = "instrument_identifiers"
    __table_args__ = (
        CheckConstraint(
            "scheme IN ('ticker', 'cik', 'figi', 'isin', 'cusip', 'occ', 'yahoo')",
            name="ck_instrument_identifiers_scheme",
        ),
        UniqueConstraint(
            "instrument_id",
            "scheme",
            "value",
            "valid_from",
            name="uq_identifier_validity",
        ),
        Index("ix_ref_instrument_identifiers_scheme_value", "scheme", "value"),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey(f"{SCHEMA}.instruments.id")
    )
    scheme: Mapped[str] = mapped_column(Text)
    value: Mapped[str] = mapped_column(Text)
    valid_from: Mapped[dt.date] = mapped_column(Date)
    valid_to: Mapped[dt.date | None] = mapped_column(Date)
    source: Mapped[str] = mapped_column(Text)
    retrieved_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class OptionContract(_Provenance, Base):
    __tablename__ = "option_contracts"
    __table_args__ = (
        CheckConstraint("\"right\" IN ('C', 'P')", name="ck_option_contracts_right"),
        CheckConstraint(
            "style IN ('American', 'European')", name="ck_option_contracts_style"
        ),
        CheckConstraint("strike > 0", name="ck_option_contracts_strike_positive"),
        CheckConstraint("multiplier > 0", name="ck_option_contracts_multiplier"),
        {"schema": SCHEMA},
    )

    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey(f"{SCHEMA}.instruments.id"), primary_key=True
    )
    underlying_instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey(f"{SCHEMA}.instruments.id")
    )
    right: Mapped[str] = mapped_column(CHAR(1))
    strike: Mapped[Decimal] = mapped_column(Numeric(20, 8))
    expiry: Mapped[dt.date] = mapped_column(Date)
    style: Mapped[str] = mapped_column(Text)
    multiplier: Mapped[int] = mapped_column(Integer, server_default=text("100"))
    multiplier_basis: Mapped[str] = mapped_column(
        Text, server_default=text("'convention'")
    )
    deliverable: Mapped[str | None] = mapped_column(Text)


class BondTerms(_Provenance, Base):
    __tablename__ = "bond_terms"
    __table_args__ = (
        CheckConstraint("maturity_date > issue_date", name="ck_bond_terms_dates"),
        CheckConstraint("face > 0", name="ck_bond_terms_face"),
        {"schema": SCHEMA},
    )

    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey(f"{SCHEMA}.instruments.id"), primary_key=True
    )
    issuer: Mapped[str] = mapped_column(Text)
    coupon_rate: Mapped[Decimal] = mapped_column(Numeric(12, 8))
    coupon_frequency: Mapped[int] = mapped_column(SmallInteger)
    day_count: Mapped[str] = mapped_column(Text)
    issue_date: Mapped[dt.date] = mapped_column(Date)
    maturity_date: Mapped[dt.date] = mapped_column(Date)
    face: Mapped[Decimal] = mapped_column(Numeric(20, 4))
    currency: Mapped[str] = mapped_column(
        CHAR(3), ForeignKey(f"{SCHEMA}.currencies.code")
    )
    callable: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    # Used only when the D9 credit-spread flag is on; ships unused.
    credit_spread: Mapped[Decimal | None] = mapped_column(Numeric(12, 8))


class FxPair(_Provenance, Base):
    __tablename__ = "fx_pairs"
    __table_args__ = (
        CheckConstraint("base_currency <> quote_currency", name="ck_fx_pairs_distinct"),
        UniqueConstraint("base_currency", "quote_currency", name="uq_fx_pairs_pair"),
        {"schema": SCHEMA},
    )

    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey(f"{SCHEMA}.instruments.id"), primary_key=True
    )
    base_currency: Mapped[str] = mapped_column(
        CHAR(3), ForeignKey(f"{SCHEMA}.currencies.code")
    )
    quote_currency: Mapped[str] = mapped_column(
        CHAR(3), ForeignKey(f"{SCHEMA}.currencies.code")
    )


class InstrumentLocation(_Provenance, Base):
    __tablename__ = "instrument_locations"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('hq_sec', 'manual')", name="ck_instrument_locations_kind"
        ),
        {"schema": SCHEMA},
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey(f"{SCHEMA}.instruments.id")
    )
    kind: Mapped[str] = mapped_column(Text)
    address: Mapped[str | None] = mapped_column(Text)
    lat: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    lon: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    as_of: Mapped[dt.date | None] = mapped_column(Date)
    # SEC business address (kind hq_sec); empty for manual locations (migration 0006).
    street1: Mapped[str | None] = mapped_column(Text)
    street2: Mapped[str | None] = mapped_column(Text)
    city: Mapped[str | None] = mapped_column(Text)
    state_or_country: Mapped[str | None] = mapped_column(Text)
    state_or_country_description: Mapped[str | None] = mapped_column(Text)
    zip_code: Mapped[str | None] = mapped_column(Text)


class InstrumentClassification(_Provenance, Base):
    """Sector and industry, one row per instrument (migration 0013, D32).

    Written by the classify_holdings job; a refresh overwrites the row and retrieved_at
    says when. Instruments with no row are unclassified.
    """

    __tablename__ = "instrument_classifications"
    __table_args__ = {"schema": SCHEMA}

    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey(f"{SCHEMA}.instruments.id"), primary_key=True
    )
    sector: Mapped[str | None] = mapped_column(Text)
    industry: Mapped[str | None] = mapped_column(Text)
