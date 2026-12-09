"""Sector and industry per instrument, with the source and retrieval time of each value.

Filled by the ``classify_holdings`` job from yfinance (D32, unofficial and delayed).
Only the latest classification per instrument is kept; a refresh overwrites it, and
``retrieved_at`` says when. Instruments with no row are shown as unclassified.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-09

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "ref"


def upgrade() -> None:
    op.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {SCHEMA}.instrument_classifications (
            instrument_id BIGINT PRIMARY KEY REFERENCES {SCHEMA}.instruments(id),
            sector TEXT,
            industry TEXT,
            source TEXT NOT NULL,
            retrieved_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )


def downgrade() -> None:
    op.execute(f"DROP TABLE IF EXISTS {SCHEMA}.instrument_classifications")
