"""Disable the news_refresh job definition: no code registers it any more.

The row is kept, not deleted, so its history stays.

Its last failed run no longer shows on HOME.

Revision ID: 0023
Revises: 0022
"""

from __future__ import annotations

from alembic import op

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "UPDATE jobs.definitions SET enabled = false WHERE name = 'news_refresh'"
    )


def downgrade() -> None:
    op.execute("UPDATE jobs.definitions SET enabled = true WHERE name = 'news_refresh'")
