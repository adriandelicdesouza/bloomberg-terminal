"""Drop the stored-news table (#151): news is live now and nothing is stored.

0018 created source.news_headlines for a stored-news job. Headlines are now fetched live
and cached in memory only, so the table and its rows are removed. Approved by the owner
on 2026-12-10. The downgrade recreates the empty table, not the removed rows.

Revision ID: 0019
Revises: 0018
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("DROP TABLE IF EXISTS source.news_headlines")


def downgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS source.news_headlines (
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
        "CREATE INDEX IF NOT EXISTS ix_news_headlines_published "
        "ON source.news_headlines (published DESC)"
    )
