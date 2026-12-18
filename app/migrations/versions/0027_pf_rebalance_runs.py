"""RBAL run history: an append-only log of every optimiser run (spec 04).

Each run stores its inputs, its input hash and its result. A trigger rejects UPDATE,
DELETE and TRUNCATE, the same rule as ``pf.trades`` and ``pf.cash_ledger``. A correction
is a new run, never an edit.

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-18

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PF = "pf"


def upgrade() -> None:
    op.execute(
        f"""
        CREATE TABLE {PF}.rebalance_runs (
            id BIGSERIAL PRIMARY KEY,
            account_id BIGINT NOT NULL REFERENCES {PF}.accounts(id),
            run_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            as_of_date DATE NOT NULL,
            status TEXT NOT NULL,
            input_hash CHAR(64) NOT NULL,
            inputs JSONB NOT NULL,
            result JSONB NOT NULL
        )
        """
    )
    op.execute(
        f"CREATE TRIGGER rebalance_runs_append_only "
        f"BEFORE UPDATE OR DELETE ON {PF}.rebalance_runs "
        f"FOR EACH ROW EXECUTE FUNCTION {PF}.reject_mutation()"
    )
    op.execute(
        f"CREATE TRIGGER rebalance_runs_no_truncate "
        f"BEFORE TRUNCATE ON {PF}.rebalance_runs "
        f"FOR EACH STATEMENT EXECUTE FUNCTION {PF}.reject_mutation()"
    )


def downgrade() -> None:
    op.execute(
        f"DROP TRIGGER IF EXISTS rebalance_runs_no_truncate ON {PF}.rebalance_runs"
    )
    op.execute(
        f"DROP TRIGGER IF EXISTS rebalance_runs_append_only ON {PF}.rebalance_runs"
    )
    op.execute(f"DROP TABLE IF EXISTS {PF}.rebalance_runs")
