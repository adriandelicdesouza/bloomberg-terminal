"""ORM models for schemas ``val`` (valuations, belief runs, audit) and ``sig`` (#72).

Table definitions mirror app/migrations/versions/0004_source_fin_val_jobs.py.
Alembic remains the source of truth for DDL. All rows are append-only by
convention (docs/spec/03-data-model.md, Immutability): a rerun inserts a row.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.api.db.base import Base

VAL = "val"
SIG = "sig"


def _pk() -> Any:
    return mapped_column(BigInteger, Identity(), primary_key=True)


def _instrument() -> Any:
    return mapped_column(BigInteger, ForeignKey("ref.instruments.id"))


def _run_ts() -> Any:
    return mapped_column(DateTime(timezone=True), server_default=func.now())


class ValuationRun(Base):
    __tablename__ = "runs"
    __table_args__ = (
        CheckConstraint("trigger IN ('nightly', 'filing', 'manual')", name="trigger"),
        Index("ix_val_runs_instrument_ts", "instrument_id", "run_ts"),
        {"schema": VAL},
    )

    id: Mapped[int] = _pk()
    instrument_id: Mapped[int] = _instrument()
    run_ts: Mapped[dt.datetime] = _run_ts()
    engine_version: Mapped[str] = mapped_column(Text)
    module_versions: Mapped[dict] = mapped_column(JSONB)
    input_hash: Mapped[str] = mapped_column(Text)
    output_hash: Mapped[str | None] = mapped_column(Text)
    inputs: Mapped[dict] = mapped_column(JSONB)  # each input with source and timestamp
    per_share: Mapped[Decimal | None] = mapped_column(Numeric(24, 8))
    enterprise_value: Mapped[Decimal | None] = mapped_column(Numeric(28, 4))
    equity_value: Mapped[Decimal | None] = mapped_column(Numeric(28, 4))
    currency: Mapped[str] = mapped_column(Text)
    trace: Mapped[dict | None] = mapped_column(JSONB)
    trigger: Mapped[str] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)


class BeliefRun(Base):
    __tablename__ = "belief_runs"
    __table_args__ = (
        Index("ix_val_belief_runs_instrument_ts", "instrument_id", "run_ts"),
        {"schema": VAL},
    )

    id: Mapped[int] = _pk()
    instrument_id: Mapped[int] = _instrument()
    run_ts: Mapped[dt.datetime] = _run_ts()
    geometry_version: Mapped[str] = mapped_column(Text)
    engine_version: Mapped[str] = mapped_column(Text)
    draws: Mapped[int] = mapped_column(Integer)
    seed: Mapped[int | None] = mapped_column(Integer)
    percentiles: Mapped[dict] = mapped_column(
        JSONB
    )  # {"p5": ..., "p50": ..., "p95": ...}
    mean: Mapped[Decimal | None] = mapped_column(Numeric(24, 8))
    sd: Mapped[Decimal | None] = mapped_column(Numeric(24, 8))
    coverage_note: Mapped[str | None] = mapped_column(Text)
    valuation_run_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey(f"{VAL}.runs.id")
    )


class PeerSet(Base):
    """The peers a user picked for one subject instrument (#744). Replaced on save."""

    __tablename__ = "peer_sets"
    __table_args__ = {"schema": VAL}

    instrument_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("ref.instruments.id"), primary_key=True
    )
    peer_ids: Mapped[list[int]] = mapped_column(ARRAY(BigInteger), default=list)
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Audit(Base):
    __tablename__ = "audit"
    __table_args__ = (
        Index("ix_val_audit_instrument_ts", "instrument_id", "run_ts"),
        {"schema": VAL},
    )

    id: Mapped[int] = _pk()
    instrument_id: Mapped[int] = _instrument()
    run_ts: Mapped[dt.datetime] = _run_ts()
    valuation_run_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey(f"{VAL}.runs.id")
    )
    engine_value: Mapped[Decimal | None] = mapped_column(Numeric(24, 8))
    oracle_value: Mapped[Decimal | None] = mapped_column(Numeric(24, 8))
    geometry_median: Mapped[Decimal | None] = mapped_column(Numeric(24, 8))
    prior_value: Mapped[Decimal | None] = mapped_column(Numeric(24, 8))
    gaps: Mapped[dict] = mapped_column(JSONB)
    checks: Mapped[dict] = mapped_column(
        JSONB
    )  # {row: {"threshold": ..., "pass": bool}}
    passed: Mapped[bool | None]


class Score(Base):
    __tablename__ = "scores"
    __table_args__ = (
        Index("ix_sig_scores_instrument_ts", "instrument_id", "run_ts"),
        {"schema": SIG},
    )

    id: Mapped[int] = _pk()
    instrument_id: Mapped[int] = _instrument()
    run_ts: Mapped[dt.datetime] = _run_ts()
    family_scores: Mapped[dict] = mapped_column(JSONB)
    combined_score: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    verdict: Mapped[str | None] = mapped_column(Text)
    inputs_hash: Mapped[str] = mapped_column(Text)
    scorer_version: Mapped[str] = mapped_column(Text)


class Scenario(Base):
    """A named DCF scenario for one equity. Its versions hold the inputs and results."""

    __tablename__ = "scenarios"
    __table_args__ = (
        UniqueConstraint("instrument_id", "name", name="uq_val_scenarios_name"),
        {"schema": VAL},
    )

    id: Mapped[int] = _pk()
    instrument_id: Mapped[int] = _instrument()
    name: Mapped[str] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ScenarioVersion(Base):
    """One saved version of a scenario. Append-only: a change is a new version."""

    __tablename__ = "scenario_versions"
    __table_args__ = (
        CheckConstraint("version >= 1", name="version_positive"),
        UniqueConstraint("scenario_id", "version", name="uq_val_scenario_versions"),
        {"schema": VAL},
    )

    id: Mapped[int] = _pk()
    scenario_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("val.scenarios.id"))
    version: Mapped[int] = mapped_column(Integer)
    inputs: Mapped[dict] = mapped_column(JSONB)
    result: Mapped[dict] = mapped_column(JSONB)
    engine_version: Mapped[str] = mapped_column(Text)
    saved_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
