"""Record where each instrument identifier came from and when it was retrieved.

The CIK lookup (#SEC ticker list) stores a ticker-to-CIK mapping. Every stored
value keeps its source and retrieval time (CLAUDE.md: never fabricate sources).
Existing rows are left with a null source, which the API reports as unknown.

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
    # ADD COLUMN IF NOT EXISTS: the baseline already defines these columns.
    op.execute(
        f"ALTER TABLE {SCHEMA}.instrument_identifiers "
        "ADD COLUMN IF NOT EXISTS source text NULL"
    )
    op.execute(
        f"ALTER TABLE {SCHEMA}.instrument_identifiers "
        "ADD COLUMN IF NOT EXISTS retrieved_at timestamptz "
        "DEFAULT now() NULL"
    )


def downgrade() -> None:
    # Keep the columns: the baseline defines them as NOT NULL, so dropping them
    # here would undo baseline schema rather than this revision.
    pass
