"""Integrity log for trade changes (TRD modernization): append-only.

Every booking, reversal and later edit, TP/SL close and option event writes one row in
the same transaction. Rows are never updated or deleted: a trigger rejects both.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE pf.integrity_log (
            id BIGSERIAL PRIMARY KEY,
            logged_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            actor TEXT NOT NULL,
            action TEXT NOT NULL,
            entity TEXT NOT NULL,
            entity_id BIGINT,
            before_value JSONB,
            after_value JSONB,
            reason TEXT
        )
        """
    )
    op.execute(
        "CREATE INDEX ix_pf_integrity_log_entity"
        " ON pf.integrity_log (entity, entity_id)"
    )
    op.execute(
        """
        CREATE FUNCTION pf.integrity_log_append_only() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'pf.integrity_log is append-only';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER integrity_log_no_update_delete
        BEFORE UPDATE OR DELETE ON pf.integrity_log
        FOR EACH ROW EXECUTE FUNCTION pf.integrity_log_append_only()
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE pf.integrity_log")
    op.execute("DROP FUNCTION pf.integrity_log_append_only()")
