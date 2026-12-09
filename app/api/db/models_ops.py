"""ORM models for schemas ``jobs``, ``notify``, ``ai`` and ``fx`` (#72).

Table definitions mirror app/migrations/versions/0004_source_fin_val_jobs.py.
Alembic remains the source of truth for DDL. The procrastinate queue tables are
not here (they come with #136). ``fx.research_runs`` is only an index of the
forex ledger file, rebuilt from it (D11, D13).
"""

from __future__ import annotations

import datetime as dt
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
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.api.db.base import Base

JOBS = "jobs"
NOTIFY = "notify"
AI = "ai"
FX = "fx"


def _pk() -> Any:
    return mapped_column(BigInteger, Identity(), primary_key=True)


def _now() -> Any:
    return mapped_column(DateTime(timezone=True), server_default=func.now())


# -------------------------------------------------------------------- jobs
class JobDefinition(Base):
    __tablename__ = "definitions"
    __table_args__ = {"schema": JOBS}

    name: Mapped[str] = mapped_column(Text, primary_key=True)
    schedule: Mapped[str] = mapped_column(
        Text
    )  # cron expression, exchange time zone noted in it
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    universe: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    description: Mapped[str | None] = mapped_column(Text)


class JobRun(Base):
    __tablename__ = "runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed', 'skipped')",
            name="status",
        ),
        UniqueConstraint("idempotency_key", name="uq_runs_idempotency_key"),
        Index("ix_jobs_runs_definition_started", "definition", "started_at"),
        {"schema": JOBS},
    )

    id: Mapped[int] = _pk()
    definition: Mapped[str] = mapped_column(
        Text, ForeignKey(f"{JOBS}.definitions.name")
    )
    started_at: Mapped[dt.datetime] = _now()
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(Text)
    counts: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    error: Mapped[str | None] = mapped_column(Text)
    log_excerpt: Mapped[str | None] = mapped_column(Text)
    parameters: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    idempotency_key: Mapped[str] = mapped_column(Text)


class DataQuality(Base):
    __tablename__ = "data_quality"
    __table_args__ = (
        Index("ix_jobs_data_quality_flag", "flag"),
        {"schema": JOBS},
    )

    id: Mapped[int] = _pk()
    run_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey(f"{JOBS}.runs.id")
    )
    instrument_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("ref.instruments.id")
    )
    flag: Mapped[str] = mapped_column(Text)
    detail: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[dt.datetime] = _now()


# ------------------------------------------------------------------ notify
class Rule(Base):
    __tablename__ = "rules"
    __table_args__ = (
        CheckConstraint("kind IN ('threshold', 'tp_sl', 'holding')", name="kind"),
        {"schema": NOTIFY},
    )

    id: Mapped[int] = _pk()
    kind: Mapped[str] = mapped_column(Text)
    target: Mapped[str] = mapped_column(Text)
    condition: Mapped[dict] = mapped_column(JSONB)
    enabled: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    created_at: Mapped[dt.datetime] = _now()


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (
        CheckConstraint("severity IN ('info', 'warning', 'critical')", name="severity"),
        Index("ix_notify_events_ts", "ts"),
        {"schema": NOTIFY},
    )

    id: Mapped[int] = _pk()
    rule_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey(f"{NOTIFY}.rules.id")
    )
    ts: Mapped[dt.datetime] = _now()
    payload: Mapped[dict] = mapped_column(JSONB)
    severity: Mapped[str] = mapped_column(Text)
    acknowledged: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    acked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))


class Outbound(Base):
    __tablename__ = "outbound"
    __table_args__ = (
        CheckConstraint(
            "status IN ('suppressed', 'pending', 'sent', 'failed')", name="status"
        ),
        {"schema": NOTIFY},
    )

    id: Mapped[int] = _pk()
    event_id: Mapped[int] = mapped_column(BigInteger, ForeignKey(f"{NOTIFY}.events.id"))
    channel: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    attempted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)


class Digest(Base):
    __tablename__ = "digests"
    __table_args__ = (
        UniqueConstraint("digest_date", name="uq_digests_digest_date"),
        {"schema": NOTIFY},
    )

    id: Mapped[int] = _pk()
    digest_date: Mapped[dt.date] = mapped_column(Date)
    body: Mapped[str] = mapped_column(Text)  # Markdown
    headlines: Mapped[list] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    created_at: Mapped[dt.datetime] = _now()


# ---------------------------------------------------------------------- ai
class Draft(Base):
    __tablename__ = "drafts"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('narrative', 'trade_proposal', 'watchlist_change', "
            "'order_level_change')",
            name="kind",
        ),
        CheckConstraint("provider IN ('claude_cli', 'api')", name="provider"),
        CheckConstraint(
            "status IN ('draft', 'approved', 'rejected', 'applied')", name="status"
        ),
        {"schema": AI},
    )

    id: Mapped[int] = _pk()
    kind: Mapped[str] = mapped_column(Text)
    subject: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    proposal: Mapped[dict | None] = mapped_column(JSONB)
    model: Mapped[str] = mapped_column(Text)
    provider: Mapped[str] = mapped_column(Text)
    tool_calls: Mapped[list] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    status: Mapped[str] = mapped_column(Text, server_default=text("'draft'"))
    created_at: Mapped[dt.datetime] = _now()
    decided_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    run_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey(f"{AI}.runs.id"))


class AiRun(Base):
    __tablename__ = "runs"
    __table_args__ = {"schema": AI}

    id: Mapped[int] = _pk()
    runner: Mapped[str] = mapped_column(Text)  # e.g. claude_cli
    prompt_id: Mapped[str] = mapped_column(Text)
    started_at: Mapped[dt.datetime] = _now()
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    exit_status: Mapped[int | None]
    usage_note: Mapped[str | None] = mapped_column(Text)


# ---------------------------------------------------------------------- fx
class ResearchRun(Base):
    """Index of forex ledger records; the JSONL ledger is the source of truth."""

    __tablename__ = "research_runs"
    __table_args__ = (
        UniqueConstraint("run_id", name="uq_research_runs_run_id"),
        {"schema": FX},
    )

    id: Mapped[int] = _pk()
    run_id: Mapped[str] = mapped_column(Text)
    stage: Mapped[str] = mapped_column(Text)
    config_hash: Mapped[str] = mapped_column(Text)
    result: Mapped[dict] = mapped_column(JSONB)
    ts: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    indexed_at: Mapped[dt.datetime] = _now()
