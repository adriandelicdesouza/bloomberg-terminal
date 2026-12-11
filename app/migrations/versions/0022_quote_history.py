"""Quote history for held and traded securities (TRD intraday TP/SL, D52).

Append-only by convention and enforced by a trigger, like ``pf.integrity_log``. Each row
is one delayed quote snapshot with its source and retrieval time. ``quoted_at`` is the
time the source gave for the quote; the unique key makes a re-run a no-op.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE market.quote_history (
            id BIGSERIAL PRIMARY KEY,
            instrument_id BIGINT NOT NULL REFERENCES ref.instruments(id),
            quoted_at TIMESTAMPTZ NOT NULL,
            last NUMERIC(20, 8) NOT NULL CHECK (last > 0),
            bid NUMERIC(20, 8) CHECK (bid IS NULL OR bid >= 0),
            ask NUMERIC(20, 8) CHECK (ask IS NULL OR ask >= 0),
            source TEXT NOT NULL,
            retrieved_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_market_quote_history UNIQUE (instrument_id, quoted_at, source)
        )
        """
    )
    op.execute(
        """
        CREATE FUNCTION market.quote_history_append_only() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'market.quote_history is append-only';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER quote_history_no_update_delete
        BEFORE UPDATE OR DELETE ON market.quote_history
        FOR EACH ROW EXECUTE FUNCTION market.quote_history_append_only()
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE market.quote_history")
    op.execute("DROP FUNCTION market.quote_history_append_only()")
