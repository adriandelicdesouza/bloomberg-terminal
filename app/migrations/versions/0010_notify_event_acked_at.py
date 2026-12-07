"""Alert events record when they were acknowledged (M5 #151, ALRT page).

Adds ``notify.events.acked_at``. The existing ``acknowledged`` flag stays and is set
together with ``acked_at`` by the ack route. Nullable: old rows stay unacked.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-07

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "events",
        sa.Column("acked_at", sa.DateTime(timezone=True), nullable=True),
        schema="notify",
    )


def downgrade() -> None:
    op.drop_column("events", "acked_at", schema="notify")
