"""Vol surface inputs carry the fit time and fit error (issue #108, D19a.2, D19a.4).

- ``market.vol_surface_inputs.expiry_years``: the year fraction the fit used
  (ACT/365), so the stored expiry date and the fit time do not have to be
  reconciled.
- ``market.vol_surface_inputs.fit_rmse``: RMSE of the slice fit in total
  variance, NULL when the slice was not fitted (raw_interp).

Both columns are nullable: the table holds no rows that predate this revision.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-07

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MARKET = "market"
TABLE = "vol_surface_inputs"


def upgrade() -> None:
    op.add_column(
        TABLE,
        sa.Column("expiry_years", sa.Numeric(12, 8), nullable=True),
        schema=MARKET,
    )
    op.add_column(
        TABLE,
        sa.Column("fit_rmse", sa.Numeric(20, 12), nullable=True),
        schema=MARKET,
    )
    op.create_check_constraint(
        "ck_vol_surface_inputs_expiry_years",
        TABLE,
        "expiry_years IS NULL OR expiry_years > 0",
        schema=MARKET,
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_vol_surface_inputs_expiry_years", TABLE, schema=MARKET, type_="check"
    )
    op.drop_column(TABLE, "fit_rmse", schema=MARKET)
    op.drop_column(TABLE, "expiry_years", schema=MARKET)
