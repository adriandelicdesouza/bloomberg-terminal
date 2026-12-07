"""Structured address on ref.instrument_locations (D42, issue #254).

The SEC headquarters address (submissions ``addresses.business``) is stored in the
existing ``ref.instrument_locations`` table, whose ``kind`` values are ``hq_sec`` and
``manual``. The single ``address`` text column stays; the SEC fields are added as
nullable columns. Manual extra locations use the same table and leave them empty.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-07

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

REF = "ref"
TABLE = "instrument_locations"
COLUMNS = (
    "street1",
    "street2",
    "city",
    "state_or_country",
    "state_or_country_description",
    "zip_code",
)


def upgrade() -> None:
    for name in COLUMNS:
        op.add_column(TABLE, sa.Column(name, sa.Text(), nullable=True), schema=REF)


def downgrade() -> None:
    for name in reversed(COLUMNS):
        op.drop_column(TABLE, name, schema=REF)
