"""Saved peer sets for the VAL comparables panel (#744).

One row per subject instrument holds the peer instrument ids the user picked. The set
is a user choice, not a valuation output, so it is replaced in place on save.

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-28

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0028"
down_revision: str | None = "0027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE val.peer_sets (
            instrument_id BIGINT PRIMARY KEY REFERENCES ref.instruments(id),
            peer_ids BIGINT[] NOT NULL DEFAULT ARRAY[]::BIGINT[],
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT ck_peer_sets_max CHECK (cardinality(peer_ids) <= 50),
            CONSTRAINT ck_peer_sets_not_self
                CHECK (NOT (instrument_id = ANY (peer_ids)))
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS val.peer_sets")
