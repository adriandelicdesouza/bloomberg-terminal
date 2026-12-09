"""Make data_quality.run_id optional: on-demand hydrate requests have no run.

Existing rows keep their run ids. The change only drops a NOT NULL constraint.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-09

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TABLE jobs.data_quality ALTER COLUMN run_id DROP NOT NULL")


def downgrade() -> None:
    op.execute("DELETE FROM jobs.data_quality WHERE run_id IS NULL")
    op.execute("ALTER TABLE jobs.data_quality ALTER COLUMN run_id SET NOT NULL")
