"""Job queue: procrastinate 3.12.0 schema in schema ``jobs`` (D26, issue #136).

The SQL is frozen from procrastinate's own ``schema.sql`` (ERP D41 precedent) in
app/migrations/sql/procrastinate_3_12_0.sql. Upgrading procrastinate later needs
a new revision that applies its migration files. Its objects all start with
``procrastinate_`` and live next to the platform's jobs.definitions/runs tables.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-06

"""

from collections.abc import Sequence
from pathlib import Path

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SQL = Path(__file__).resolve().parent.parent / "sql" / "procrastinate_3_12_0.sql"


def upgrade() -> None:
    op.execute("CREATE SCHEMA IF NOT EXISTS jobs")
    op.execute("SET LOCAL search_path TO jobs")
    op.execute(SQL.read_text(encoding="utf-8"))
    op.execute("SET LOCAL search_path TO public")


def downgrade() -> None:
    # Drop only procrastinate's objects; jobs.definitions/runs/data_quality
    # belong to 0004.
    op.execute(
        """
        DO $$
        DECLARE r record;
        BEGIN
            FOR r IN SELECT tablename FROM pg_tables
                     WHERE schemaname = 'jobs' AND tablename LIKE 'procrastinate%' LOOP
                EXECUTE format('DROP TABLE IF EXISTS jobs.%I CASCADE', r.tablename);
            END LOOP;
            FOR r IN SELECT p.oid::regprocedure AS sig FROM pg_proc p
                     JOIN pg_namespace n ON n.oid = p.pronamespace
                     WHERE n.nspname = 'jobs' AND p.proname LIKE 'procrastinate%' LOOP
                EXECUTE format('DROP FUNCTION IF EXISTS %s CASCADE', r.sig);
            END LOOP;
            FOR r IN SELECT t.typname FROM pg_type t
                     JOIN pg_namespace n ON n.oid = t.typnamespace
                     WHERE n.nspname = 'jobs' AND t.typname LIKE 'procrastinate%'
                       AND t.typtype IN ('e', 'c') LOOP
                EXECUTE format('DROP TYPE IF EXISTS jobs.%I CASCADE', r.typname);
            END LOOP;
        END $$;
        """
    )
