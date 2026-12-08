"""Record where each instrument identifier came from and when it was retrieved.

The CIK lookup (#SEC ticker list) stores a ticker-to-CIK mapping. Every stored
value keeps its source and retrieval time (CLAUDE.md: never fabricate sources).
Existing rows are left with a null source, which the API reports as unknown.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-08

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "ref"


def upgrade() -> None:
    op.add_column(
        "instrument_identifiers",
        sa.Column("source", sa.Text(), nullable=True),
        schema=SCHEMA,
    )
    op.add_column(
        "instrument_identifiers",
        sa.Column(
            "retrieved_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=True,
        ),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_column("instrument_identifiers", "retrieved_at", schema=SCHEMA)
    op.drop_column("instrument_identifiers", "source", schema=SCHEMA)
