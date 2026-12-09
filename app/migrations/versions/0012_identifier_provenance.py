"""Record where each instrument identifier came from and when it was retrieved.

The CIK lookup (#SEC ticker list) stores a ticker-to-CIK mapping. Every stored
value keeps its source and retrieval time (CLAUDE.md: never fabricate sources).
The 0001 baseline already has these columns; this step only adds them where missing.

The baseline (0001) already creates ``instrument_identifiers`` with the
provenance columns (``source``, ``retrieved_at``) through ``_provenance()``.
So on a database built from the baseline those columns exist, and adding them
again fails with DuplicateColumn. This revision adds them only when missing,
which makes it a no-op on the baseline and still fixes any older table.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-08

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "ref"


def upgrade() -> None:
    # The 0001 baseline already creates both columns (NOT NULL), so a fresh
    # database has them. Databases created before that need them added.
    op.execute(
        f"ALTER TABLE {SCHEMA}.instrument_identifiers "
        "ADD COLUMN IF NOT EXISTS source TEXT"
    )
    op.execute(
        f"ALTER TABLE {SCHEMA}.instrument_identifiers "
        "ADD COLUMN IF NOT EXISTS retrieved_at TIMESTAMPTZ DEFAULT now()"
    )


def downgrade() -> None:
    # The columns belong to the 0001 baseline; dropping them here would break it.
    pass
