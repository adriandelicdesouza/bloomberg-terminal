"""Instrument identifiers always record when they were retrieved (NOT NULL).

Migration 0012 added ``retrieved_at`` with a default but no NOT NULL, so databases that
ran from base have it nullable. The ORM and the provenance rule (CLAUDE.md: every stored
value keeps its retrieval time) say NOT NULL. Rows without a retrieval time are never
backfilled with an invented timestamp: the migration stops and lists the count instead.

Revision ID: 0017
Revises: 0016

"""

from collections.abc import Sequence

from alembic import op
from sqlalchemy import text

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    missing = bind.execute(
        text(
            "SELECT count(*) FROM ref.instrument_identifiers WHERE retrieved_at IS NULL"
        )
    ).scalar_one()
    if missing:
        raise RuntimeError(
            f"{missing} ref.instrument_identifiers rows have no retrieved_at; "
            "set their retrieval time from the source before this migration runs"
        )
    op.execute(
        "ALTER TABLE ref.instrument_identifiers ALTER COLUMN retrieved_at SET NOT NULL"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE ref.instrument_identifiers ALTER COLUMN retrieved_at DROP NOT NULL"
    )
