"""Schema slices source, fin, val, sig, jobs, notify, ai and fx (issue #72).

Entities from docs/spec/03-data-model.md:

- source: providers, provider_fetches (append-only fetch audit, ported from ERP
  m2-ingestion 0003), filings, reported_facts.
- fin: holdings_13f, insider_tx, short_interest, datasets.
- val: runs, belief_runs, audit.  sig: scores.
- jobs: definitions, runs, data_quality (the procrastinate queue tables come
  with #136).
- notify: rules, events, outbound, digests.
- ai: runs, drafts.
- fx: research_runs (an index of the forex ledger file, rebuilt from it).

Money, prices and values are NUMERIC. Externally sourced rows carry source
and retrieved_at. ORM models: app/api/db/models_{source,val,ops}.py.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-06

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy import Text
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMAS = ("source", "fin", "val", "sig", "jobs", "notify", "ai", "fx")


def upgrade() -> None:
    for schema in SCHEMAS:
        op.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")

    op.create_table(
        "runs",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("runner", sa.Text(), nullable=False),
        sa.Column("prompt_id", sa.Text(), nullable=False),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("exit_status", sa.Integer(), nullable=True),
        sa.Column("usage_note", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_runs")),
        schema="ai",
    )
    op.create_table(
        "research_runs",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("run_id", sa.Text(), nullable=False),
        sa.Column("stage", sa.Text(), nullable=False),
        sa.Column("config_hash", sa.Text(), nullable=False),
        sa.Column("result", postgresql.JSONB(astext_type=Text()), nullable=False),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "indexed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_research_runs")),
        sa.UniqueConstraint("run_id", name="uq_research_runs_run_id"),
        schema="fx",
    )
    op.create_table(
        "definitions",
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("schedule", sa.Text(), nullable=False),
        sa.Column(
            "enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.Column(
            "universe",
            postgresql.JSONB(astext_type=Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("description", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("name", name=op.f("pk_definitions")),
        schema="jobs",
    )
    op.create_table(
        "digests",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("digest_date", sa.Date(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "headlines",
            postgresql.JSONB(astext_type=Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_digests")),
        sa.UniqueConstraint("digest_date", name="uq_digests_digest_date"),
        schema="notify",
    )
    op.create_table(
        "rules",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("target", sa.Text(), nullable=False),
        sa.Column("condition", postgresql.JSONB(astext_type=Text()), nullable=False),
        sa.Column(
            "enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ('threshold', 'tp_sl', 'holding')", name=op.f("ck_rules_kind")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rules")),
        schema="notify",
    )
    op.create_table(
        "providers",
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column(
            "enabled", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
        sa.Column("terms_url", sa.Text(), nullable=True),
        sa.Column("terms_checked_at", sa.Date(), nullable=True),
        sa.Column(
            "rate_limit_per_second", sa.Numeric(precision=12, scale=4), nullable=True
        ),
        sa.Column(
            "config",
            postgresql.JSONB(astext_type=Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ('official', 'unofficial', 'reference', 'manual')",
            name=op.f("ck_providers_kind"),
        ),
        sa.PrimaryKeyConstraint("code", name=op.f("pk_providers")),
        schema="source",
    )
    op.create_table(
        "drafts",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("subject", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("proposal", postgresql.JSONB(astext_type=Text()), nullable=True),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column(
            "tool_calls",
            postgresql.JSONB(astext_type=Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "status", sa.Text(), server_default=sa.text("'draft'"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("run_id", sa.BigInteger(), nullable=True),
        sa.CheckConstraint(
            "kind IN ('narrative', 'trade_proposal', 'watchlist_change', "
            "'order_level_change')",
            name=op.f("ck_drafts_kind"),
        ),
        sa.CheckConstraint(
            "provider IN ('claude_cli', 'api')", name=op.f("ck_drafts_provider")
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'approved', 'rejected', 'applied')",
            name=op.f("ck_drafts_status"),
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["ai.runs.id"], name=op.f("fk_drafts_run_id_runs")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_drafts")),
        schema="ai",
    )
    op.create_table(
        "runs",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("definition", sa.Text(), nullable=False),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column(
            "counts",
            postgresql.JSONB(astext_type=Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("log_excerpt", sa.Text(), nullable=True),
        sa.Column(
            "parameters",
            postgresql.JSONB(astext_type=Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed', 'skipped')",
            name=op.f("ck_runs_status"),
        ),
        sa.ForeignKeyConstraint(
            ["definition"],
            ["jobs.definitions.name"],
            name=op.f("fk_runs_definition_definitions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_runs")),
        sa.UniqueConstraint("idempotency_key", name="uq_runs_idempotency_key"),
        schema="jobs",
    )
    op.create_index(
        "ix_jobs_runs_definition_started",
        "runs",
        ["definition", "started_at"],
        unique=False,
        schema="jobs",
    )
    op.create_table(
        "events",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("rule_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "ts",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("payload", postgresql.JSONB(astext_type=Text()), nullable=False),
        sa.Column("severity", sa.Text(), nullable=False),
        sa.Column(
            "acknowledged",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "severity IN ('info', 'warning', 'critical')",
            name=op.f("ck_events_severity"),
        ),
        sa.ForeignKeyConstraint(
            ["rule_id"], ["notify.rules.id"], name=op.f("fk_events_rule_id_rules")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_events")),
        schema="notify",
    )
    op.create_index(
        "ix_notify_events_ts", "events", ["ts"], unique=False, schema="notify"
    )
    op.create_table(
        "provider_fetches",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("provider_code", sa.Text(), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column(
            "params",
            postgresql.JSONB(astext_type=Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column(
            "retrieved_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("content_sha256", sa.Text(), nullable=True),
        sa.Column("content_type", sa.Text(), nullable=True),
        sa.Column("archive_path", sa.Text(), nullable=True),
        sa.Column("bytes", sa.BigInteger(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "content_sha256 IS NULL OR content_sha256 ~ '^[0-9a-f]{64}$'",
            name=op.f("ck_provider_fetches_sha256"),
        ),
        sa.ForeignKeyConstraint(
            ["provider_code"],
            ["source.providers.code"],
            name=op.f("fk_provider_fetches_provider_code_providers"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_provider_fetches")),
        schema="source",
    )
    op.create_index(
        "ix_provider_fetches_provider_time",
        "provider_fetches",
        ["provider_code", "retrieved_at"],
        unique=False,
        schema="source",
    )
    op.create_index(
        "ix_provider_fetches_sha",
        "provider_fetches",
        ["content_sha256"],
        unique=False,
        schema="source",
    )
    op.create_table(
        "insider_tx",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("accession", sa.Text(), nullable=False),
        sa.Column("line", sa.Integer(), nullable=False),
        sa.Column("filer_cik", sa.Text(), nullable=False),
        sa.Column("filer_name", sa.Text(), nullable=True),
        sa.Column("instrument_id", sa.BigInteger(), nullable=True),
        sa.Column("issuer_cik", sa.Text(), nullable=False),
        sa.Column("tx_date", sa.Date(), nullable=False),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("shares", sa.Numeric(precision=24, scale=4), nullable=False),
        sa.Column("price", sa.Numeric(precision=24, scale=6), nullable=True),
        sa.Column(
            "currency", sa.Text(), server_default=sa.text("'USD'"), nullable=False
        ),
        sa.Column("acquired_disposed", sa.Text(), nullable=True),
        sa.Column("owned_after", sa.Numeric(precision=24, scale=4), nullable=True),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column(
            "retrieved_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["ref.instruments.id"],
            name=op.f("fk_insider_tx_instrument_id_instruments"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_insider_tx")),
        sa.UniqueConstraint("accession", "line", name="uq_insider_tx_key"),
        schema="fin",
    )
    op.create_index(
        "ix_insider_tx_instrument_date",
        "insider_tx",
        ["instrument_id", "tx_date"],
        unique=False,
        schema="fin",
    )
    op.create_table(
        "short_interest",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("instrument_id", sa.BigInteger(), nullable=False),
        sa.Column("settlement_date", sa.Date(), nullable=False),
        sa.Column("short_interest", sa.Numeric(precision=24, scale=4), nullable=False),
        sa.Column("days_to_cover", sa.Numeric(precision=12, scale=4), nullable=True),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column(
            "retrieved_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["ref.instruments.id"],
            name=op.f("fk_short_interest_instrument_id_instruments"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_short_interest")),
        sa.UniqueConstraint(
            "instrument_id", "settlement_date", name="uq_short_interest_key"
        ),
        schema="fin",
    )
    op.create_table(
        "data_quality",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("run_id", sa.BigInteger(), nullable=False),
        sa.Column("instrument_id", sa.BigInteger(), nullable=True),
        sa.Column("flag", sa.Text(), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["ref.instruments.id"],
            name=op.f("fk_data_quality_instrument_id_instruments"),
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["jobs.runs.id"], name=op.f("fk_data_quality_run_id_runs")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_data_quality")),
        schema="jobs",
    )
    op.create_index(
        "ix_jobs_data_quality_flag",
        "data_quality",
        ["flag"],
        unique=False,
        schema="jobs",
    )
    op.create_table(
        "outbound",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("event_id", sa.BigInteger(), nullable=False),
        sa.Column("channel", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("attempted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "status IN ('suppressed', 'pending', 'sent', 'failed')",
            name=op.f("ck_outbound_status"),
        ),
        sa.ForeignKeyConstraint(
            ["event_id"], ["notify.events.id"], name=op.f("fk_outbound_event_id_events")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_outbound")),
        schema="notify",
    )
    op.create_table(
        "scores",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("instrument_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "run_ts",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "family_scores", postgresql.JSONB(astext_type=Text()), nullable=False
        ),
        sa.Column("combined_score", sa.Numeric(precision=12, scale=6), nullable=True),
        sa.Column("verdict", sa.Text(), nullable=True),
        sa.Column("inputs_hash", sa.Text(), nullable=False),
        sa.Column("scorer_version", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["ref.instruments.id"],
            name=op.f("fk_scores_instrument_id_instruments"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scores")),
        schema="sig",
    )
    op.create_index(
        "ix_sig_scores_instrument_ts",
        "scores",
        ["instrument_id", "run_ts"],
        unique=False,
        schema="sig",
    )
    op.create_table(
        "filings",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("cik", sa.Text(), nullable=False),
        sa.Column("accession", sa.Text(), nullable=False),
        sa.Column("form", sa.Text(), nullable=False),
        sa.Column("filed_date", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=True),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("instrument_id", sa.BigInteger(), nullable=True),
        sa.Column("fetch_id", sa.BigInteger(), nullable=True),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column(
            "retrieved_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["fetch_id"],
            ["source.provider_fetches.id"],
            name=op.f("fk_filings_fetch_id_provider_fetches"),
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["ref.instruments.id"],
            name=op.f("fk_filings_instrument_id_instruments"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_filings")),
        sa.UniqueConstraint("accession", name="uq_filings_accession"),
        schema="source",
    )
    op.create_index(
        "ix_filings_cik_filed",
        "filings",
        ["cik", "filed_date"],
        unique=False,
        schema="source",
    )
    op.create_table(
        "runs",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("instrument_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "run_ts",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("engine_version", sa.Text(), nullable=False),
        sa.Column(
            "module_versions", postgresql.JSONB(astext_type=Text()), nullable=False
        ),
        sa.Column("input_hash", sa.Text(), nullable=False),
        sa.Column("output_hash", sa.Text(), nullable=True),
        sa.Column("inputs", postgresql.JSONB(astext_type=Text()), nullable=False),
        sa.Column("per_share", sa.Numeric(precision=24, scale=8), nullable=True),
        sa.Column("enterprise_value", sa.Numeric(precision=28, scale=4), nullable=True),
        sa.Column("equity_value", sa.Numeric(precision=28, scale=4), nullable=True),
        sa.Column("currency", sa.Text(), nullable=False),
        sa.Column("trace", postgresql.JSONB(astext_type=Text()), nullable=True),
        sa.Column("trigger", sa.Text(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "trigger IN ('nightly', 'filing', 'manual')", name=op.f("ck_runs_trigger")
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["ref.instruments.id"],
            name=op.f("fk_runs_instrument_id_instruments"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_runs")),
        schema="val",
    )
    op.create_index(
        "ix_val_runs_instrument_ts",
        "runs",
        ["instrument_id", "run_ts"],
        unique=False,
        schema="val",
    )
    op.create_table(
        "holdings_13f",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("filer_cik", sa.Text(), nullable=False),
        sa.Column("filer_name", sa.Text(), nullable=True),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("cusip", sa.Text(), nullable=False),
        sa.Column("instrument_id", sa.BigInteger(), nullable=True),
        sa.Column("put_call", sa.Text(), nullable=True),
        sa.Column("shares", sa.Numeric(precision=24, scale=4), nullable=False),
        sa.Column("value", sa.Numeric(precision=24, scale=2), nullable=False),
        sa.Column(
            "currency", sa.Text(), server_default=sa.text("'USD'"), nullable=False
        ),
        sa.Column("filing_id", sa.BigInteger(), nullable=True),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column(
            "retrieved_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["filing_id"],
            ["source.filings.id"],
            name=op.f("fk_holdings_13f_filing_id_filings"),
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["ref.instruments.id"],
            name=op.f("fk_holdings_13f_instrument_id_instruments"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_holdings_13f")),
        sa.UniqueConstraint(
            "filer_cik",
            "period_end",
            "cusip",
            "put_call",
            name="uq_holdings_13f_key",
            postgresql_nulls_not_distinct=True,
        ),
        schema="fin",
    )
    op.create_table(
        "reported_facts",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("filing_id", sa.BigInteger(), nullable=False),
        sa.Column("taxonomy", sa.Text(), nullable=False),
        sa.Column("tag", sa.Text(), nullable=False),
        sa.Column("unit", sa.Text(), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=True),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("fiscal_year", sa.Integer(), nullable=True),
        sa.Column("fiscal_period", sa.Text(), nullable=True),
        sa.Column("value", sa.Numeric(precision=38, scale=6), nullable=False),
        sa.Column("decimals", sa.Integer(), nullable=True),
        sa.Column("dimension", sa.Text(), nullable=True),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column(
            "retrieved_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["filing_id"],
            ["source.filings.id"],
            name=op.f("fk_reported_facts_filing_id_filings"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reported_facts")),
        sa.UniqueConstraint(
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
        schema="source",
    )
    op.create_index(
        "ix_reported_facts_tag",
        "reported_facts",
        ["taxonomy", "tag"],
        unique=False,
        schema="source",
    )
    op.create_table(
        "audit",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("instrument_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "run_ts",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("valuation_run_id", sa.BigInteger(), nullable=True),
        sa.Column("engine_value", sa.Numeric(precision=24, scale=8), nullable=True),
        sa.Column("oracle_value", sa.Numeric(precision=24, scale=8), nullable=True),
        sa.Column("geometry_median", sa.Numeric(precision=24, scale=8), nullable=True),
        sa.Column("prior_value", sa.Numeric(precision=24, scale=8), nullable=True),
        sa.Column("gaps", postgresql.JSONB(astext_type=Text()), nullable=False),
        sa.Column("checks", postgresql.JSONB(astext_type=Text()), nullable=False),
        sa.Column("passed", sa.Boolean(), nullable=True),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["ref.instruments.id"],
            name=op.f("fk_audit_instrument_id_instruments"),
        ),
        sa.ForeignKeyConstraint(
            ["valuation_run_id"],
            ["val.runs.id"],
            name=op.f("fk_audit_valuation_run_id_runs"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit")),
        schema="val",
    )
    op.create_index(
        "ix_val_audit_instrument_ts",
        "audit",
        ["instrument_id", "run_ts"],
        unique=False,
        schema="val",
    )
    op.create_table(
        "belief_runs",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("instrument_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "run_ts",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("geometry_version", sa.Text(), nullable=False),
        sa.Column("engine_version", sa.Text(), nullable=False),
        sa.Column("draws", sa.Integer(), nullable=False),
        sa.Column("seed", sa.Integer(), nullable=True),
        sa.Column("percentiles", postgresql.JSONB(astext_type=Text()), nullable=False),
        sa.Column("mean", sa.Numeric(precision=24, scale=8), nullable=True),
        sa.Column("sd", sa.Numeric(precision=24, scale=8), nullable=True),
        sa.Column("coverage_note", sa.Text(), nullable=True),
        sa.Column("valuation_run_id", sa.BigInteger(), nullable=True),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["ref.instruments.id"],
            name=op.f("fk_belief_runs_instrument_id_instruments"),
        ),
        sa.ForeignKeyConstraint(
            ["valuation_run_id"],
            ["val.runs.id"],
            name=op.f("fk_belief_runs_valuation_run_id_runs"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_belief_runs")),
        schema="val",
    )
    op.create_index(
        "ix_val_belief_runs_instrument_ts",
        "belief_runs",
        ["instrument_id", "run_ts"],
        unique=False,
        schema="val",
    )
    op.create_table(
        "datasets",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("instrument_id", sa.BigInteger(), nullable=False),
        sa.Column("statement", sa.Text(), nullable=False),
        sa.Column("line_item", sa.Text(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("basis", sa.Text(), nullable=False),
        sa.Column("value", sa.Numeric(precision=38, scale=6), nullable=False),
        sa.Column("currency", sa.Text(), nullable=True),
        sa.Column("fact_id", sa.BigInteger(), nullable=True),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column(
            "retrieved_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "basis IN ('first_reported', 'latest_reported')",
            name=op.f("ck_datasets_basis"),
        ),
        sa.ForeignKeyConstraint(
            ["fact_id"],
            ["source.reported_facts.id"],
            name=op.f("fk_datasets_fact_id_reported_facts"),
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["ref.instruments.id"],
            name=op.f("fk_datasets_instrument_id_instruments"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_datasets")),
        sa.UniqueConstraint(
            "instrument_id",
            "statement",
            "line_item",
            "period_end",
            "basis",
            name="uq_datasets_key",
        ),
        schema="fin",
    )

    # Fetch audit is append-only (ERP m2-ingestion 0003).
    op.execute(
        """
        CREATE FUNCTION source.reject_modification() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION '%.% is append-only (% rejected)', TG_TABLE_SCHEMA,
                TG_TABLE_NAME, TG_OP USING ERRCODE = 'insufficient_privilege';
        END;
        $$
        """
    )
    op.execute(
        "CREATE TRIGGER provider_fetches_append_only BEFORE UPDATE OR DELETE "
        "ON source.provider_fetches FOR EACH ROW "
        "EXECUTE FUNCTION source.reject_modification()"
    )
    op.execute(
        "CREATE TRIGGER provider_fetches_no_truncate BEFORE TRUNCATE "
        "ON source.provider_fetches FOR EACH STATEMENT "
        "EXECUTE FUNCTION source.reject_modification()"
    )


def downgrade() -> None:
    # Every table in these schemas was created by this revision.
    for schema in reversed(SCHEMAS):
        op.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
