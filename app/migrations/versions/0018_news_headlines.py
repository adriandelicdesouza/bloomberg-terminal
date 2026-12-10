"""Stored news headlines for the NEWS page (#151).

Headlines come from the news_refresh worker job (GDELT and RSS). Each keeps its
provider, source, link, publication time and retrieval time. No body is stored. A link
is unique, so a re-fetch does nothing.

Revision ID: 0018
Revises: 0017
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "source"


def upgrade() -> None:
    op.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {SCHEMA}.news_headlines (
            id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            provider TEXT NOT NULL,
            source TEXT NOT NULL,
            query TEXT NOT NULL,
            title TEXT NOT NULL,
            link TEXT NOT NULL,
            published TIMESTAMPTZ NOT NULL,
            retrieved_at TIMESTAMPTZ NOT NULL,
            CONSTRAINT uq_news_headlines_link UNIQUE (link)
        )
        """
    )
    op.execute(
        f"CREATE INDEX IF NOT EXISTS ix_news_headlines_published "
        f"ON {SCHEMA}.news_headlines (published DESC)"
    )


def downgrade() -> None:
    op.execute(f"DROP TABLE IF EXISTS {SCHEMA}.news_headlines")
