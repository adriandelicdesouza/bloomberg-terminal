"""ORM models for schemas ``source`` (fetch audit, filings, facts) and ``fin`` (#72).

Table definitions mirror app/migrations/versions/0004_source_fin_val_jobs.py.
Alembic remains the source of truth for DDL; these models are for typed access.
Shapes follow ERP m2-ingestion
(``source.providers``, append-only ``source.provider_fetches``) where they fit
(docs/spec/03-data-model.md).
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from sqlalchemy import (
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
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.api.db.base import Base

SOURCE = "source"
FIN = "fin"
PROVIDER_KINDS = ("official", "unofficial", "reference", "manual")


class _Provenance:
    source: Mapped[str] = mapped_column(Text)
    retrieved_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


def _pk() -> Any:
    return mapped_column(BigInteger, Identity(), primary_key=True)


def _instrument(nullable: bool = False) -> Any:
    return mapped_column(
        BigInteger, ForeignKey("ref.instruments.id"), nullable=nullable
    )


# ------------------------------------------------------------------ source
class Provider(Base):
    __tablename__ = "providers"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('official', 'unofficial', 'reference', 'manual')", name="kind"
        ),
        {"schema": SOURCE},
    )

    code: Mapped[str] = mapped_column(Text, primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    terms_url: Mapped[str | None] = mapped_column(Text)
    terms_checked_at: Mapped[dt.date | None] = mapped_column(Date)
    rate_limit_per_second: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    config: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))


class ProviderFetch(Base):
    """One HTTP fetch (append-only: a trigger rejects UPDATE, DELETE and TRUNCATE)."""

    __tablename__ = "provider_fetches"
    __table_args__ = (
        CheckConstraint(
            "content_sha256 IS NULL OR content_sha256 ~ '^[0-9a-f]{64}$'", name="sha256"
        ),
        Index("ix_provider_fetches_provider_time", "provider_code", "retrieved_at"),
        Index("ix_provider_fetches_sha", "content_sha256"),
        {"schema": SOURCE},
    )

    id: Mapped[int] = _pk()
    provider_code: Mapped[str] = mapped_column(
        Text, ForeignKey(f"{SOURCE}.providers.code")
    )
    url: Mapped[str] = mapped_column(Text)
    params: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    http_status: Mapped[int | None] = mapped_column(Integer)
    retrieved_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    content_sha256: Mapped[str | None] = mapped_column(Text)
    content_type: Mapped[str | None] = mapped_column(Text)
    archive_path: Mapped[str | None] = mapped_column(Text)
    bytes: Mapped[int | None] = mapped_column(BigInteger)
    error: Mapped[str | None] = mapped_column(Text)


class Filing(_Provenance, Base):
    __tablename__ = "filings"
    __table_args__ = (
        UniqueConstraint("accession", name="uq_filings_accession"),
        Index("ix_filings_cik_filed", "cik", "filed_date"),
        {"schema": SOURCE},
    )

    id: Mapped[int] = _pk()
    cik: Mapped[str] = mapped_column(Text)
    accession: Mapped[str] = mapped_column(Text)
    form: Mapped[str] = mapped_column(Text)
    filed_date: Mapped[dt.date] = mapped_column(Date)
    period_end: Mapped[dt.date | None] = mapped_column(Date)
    url: Mapped[str] = mapped_column(Text)
    instrument_id: Mapped[int | None] = _instrument(nullable=True)
    fetch_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey(f"{SOURCE}.provider_fetches.id")
    )
    primary_document: Mapped[str | None] = mapped_column(Text)


SECTION_NAMES = ("risk_factors", "mdna")


class FilingSection(_Provenance, Base):
    """Item 1A or MD&A paragraphs extracted from one filing (#748)."""

    __tablename__ = "filing_sections"
    __table_args__ = (
        UniqueConstraint("filing_id", "section", name="uq_filing_sections_filing_id"),
        CheckConstraint("section IN ('risk_factors', 'mdna')", name="section"),
        CheckConstraint("content_sha256 ~ '^[0-9a-f]{64}$'", name="sha256"),
        {"schema": SOURCE},
    )

    id: Mapped[int] = _pk()
    filing_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey(f"{SOURCE}.filings.id")
    )
    section: Mapped[str] = mapped_column(Text)
    paragraphs: Mapped[list] = mapped_column(JSONB)
    paragraph_count: Mapped[int] = mapped_column(Integer)
    content_sha256: Mapped[str] = mapped_column(Text)
    archive_path: Mapped[str | None] = mapped_column(Text)


class FilingSectionDiff(_Provenance, Base):
    """Paragraph diff of a filing section against the prior same-family filing."""

    __tablename__ = "filing_section_diffs"
    __table_args__ = (
        UniqueConstraint(
            "filing_id",
            "prior_filing_id",
            "section",
            name="uq_filing_section_diffs_filing_id",
        ),
        CheckConstraint("section IN ('risk_factors', 'mdna')", name="section"),
        {"schema": SOURCE},
    )

    id: Mapped[int] = _pk()
    filing_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey(f"{SOURCE}.filings.id")
    )
    prior_filing_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey(f"{SOURCE}.filings.id")
    )
    section: Mapped[str] = mapped_column(Text)
    added: Mapped[list] = mapped_column(JSONB)
    removed: Mapped[list] = mapped_column(JSONB)
    hunks: Mapped[list] = mapped_column(JSONB)
    added_count: Mapped[int] = mapped_column(Integer)
    removed_count: Mapped[int] = mapped_column(Integer)
    unchanged_count: Mapped[int] = mapped_column(Integer)


class ReportedFact(_Provenance, Base):
    """One XBRL fact as reported; every FA cell links back to a row here."""

    __tablename__ = "reported_facts"
    __table_args__ = (
        UniqueConstraint(
            "filing_id",
            "taxonomy",
            "tag",
            "unit",
            "period_start",
            "period_end",
            "dimension",
            name="uq_reported_facts_key",
            postgresql_nulls_not_distinct=True,
        ),
        Index("ix_reported_facts_tag", "taxonomy", "tag"),
        {"schema": SOURCE},
    )

    id: Mapped[int] = _pk()
    filing_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey(f"{SOURCE}.filings.id")
    )
    taxonomy: Mapped[str] = mapped_column(Text)
    tag: Mapped[str] = mapped_column(Text)
    unit: Mapped[str] = mapped_column(Text)
    period_start: Mapped[dt.date | None] = mapped_column(Date)
    period_end: Mapped[dt.date] = mapped_column(Date)
    fiscal_year: Mapped[int | None] = mapped_column(Integer)
    fiscal_period: Mapped[str | None] = mapped_column(Text)
    value: Mapped[Decimal] = mapped_column(Numeric(38, 6))
    decimals: Mapped[int | None] = mapped_column(Integer)
    dimension: Mapped[str | None] = mapped_column(Text)


# --------------------------------------------------------------------- fin
class Holding13F(_Provenance, Base):
    __tablename__ = "holdings_13f"
    __table_args__ = (
        UniqueConstraint(
            "filer_cik",
            "period_end",
            "cusip",
            "put_call",
            name="uq_holdings_13f_key",
            postgresql_nulls_not_distinct=True,
        ),
        {"schema": FIN},
    )

    id: Mapped[int] = _pk()
    filer_cik: Mapped[str] = mapped_column(Text)
    filer_name: Mapped[str | None] = mapped_column(Text)
    period_end: Mapped[dt.date] = mapped_column(Date)
    cusip: Mapped[str] = mapped_column(Text)
    instrument_id: Mapped[int | None] = _instrument(nullable=True)
    put_call: Mapped[str | None] = mapped_column(Text)
    shares: Mapped[Decimal] = mapped_column(Numeric(24, 4))
    value: Mapped[Decimal] = mapped_column(Numeric(24, 2))
    currency: Mapped[str] = mapped_column(Text, server_default=text("'USD'"))
    filing_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey(f"{SOURCE}.filings.id")
    )


class InsiderTx(_Provenance, Base):
    __tablename__ = "insider_tx"
    __table_args__ = (
        UniqueConstraint("accession", "line", name="uq_insider_tx_key"),
        Index("ix_insider_tx_instrument_date", "instrument_id", "tx_date"),
        {"schema": FIN},
    )

    id: Mapped[int] = _pk()
    accession: Mapped[str] = mapped_column(Text)
    line: Mapped[int] = mapped_column(Integer)
    filer_cik: Mapped[str] = mapped_column(Text)
    filer_name: Mapped[str | None] = mapped_column(Text)
    instrument_id: Mapped[int | None] = _instrument(nullable=True)
    issuer_cik: Mapped[str] = mapped_column(Text)
    tx_date: Mapped[dt.date] = mapped_column(Date)
    code: Mapped[str] = mapped_column(Text)
    shares: Mapped[Decimal] = mapped_column(Numeric(24, 4))
    price: Mapped[Decimal | None] = mapped_column(Numeric(24, 6))
    currency: Mapped[str] = mapped_column(Text, server_default=text("'USD'"))
    acquired_disposed: Mapped[str | None] = mapped_column(Text)
    owned_after: Mapped[Decimal | None] = mapped_column(Numeric(24, 4))


class ShortInterest(_Provenance, Base):
    __tablename__ = "short_interest"
    __table_args__ = (
        UniqueConstraint(
            "instrument_id", "settlement_date", name="uq_short_interest_key"
        ),
        {"schema": FIN},
    )

    id: Mapped[int] = _pk()
    instrument_id: Mapped[int] = _instrument()
    settlement_date: Mapped[dt.date] = mapped_column(Date)
    short_interest: Mapped[Decimal] = mapped_column(Numeric(24, 4))
    days_to_cover: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))


class Dataset(_Provenance, Base):
    """Standardised statement values (ERP D10/D11 first- vs latest-reported)."""

    __tablename__ = "datasets"
    __table_args__ = (
        CheckConstraint("basis IN ('first_reported', 'latest_reported')", name="basis"),
        UniqueConstraint(
            "instrument_id",
            "statement",
            "line_item",
            "period_end",
            "basis",
            name="uq_datasets_key",
        ),
        {"schema": FIN},
    )

    id: Mapped[int] = _pk()
    instrument_id: Mapped[int] = _instrument()
    statement: Mapped[str] = mapped_column(Text)
    line_item: Mapped[str] = mapped_column(Text)
    period_end: Mapped[dt.date] = mapped_column(Date)
    basis: Mapped[str] = mapped_column(Text)
    value: Mapped[Decimal] = mapped_column(Numeric(38, 6))
    currency: Mapped[str | None] = mapped_column(Text)
    fact_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey(f"{SOURCE}.reported_facts.id")
    )
