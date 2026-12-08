"""Seed ref.currencies with the ISO 4217 codes the platform uses (issue #285).

`market.fx_daily` and the pf tables reference `ref.currencies` by foreign key,
but nothing seeded it. Rows are frozen literals (code, name, ISO minor units).
The upgrade is idempotent: existing rows are left as they are. The downgrade
removes a seeded code only when nothing references it.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-08

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SOURCE = "iso-4217 seed (#285)"

# (code, name, minor_units)  minor units per ISO 4217
SEED_ROWS: tuple[tuple[str, str, int], ...] = (
    ("USD", "US Dollar", 2),
    ("CAD", "Canadian Dollar", 2),
    ("EUR", "Euro", 2),
    ("GBP", "Pound Sterling", 2),
    ("JPY", "Yen", 0),
    ("CHF", "Swiss Franc", 2),
    ("AUD", "Australian Dollar", 2),
)


def upgrade() -> None:
    for code, name, minor in SEED_ROWS:
        op.execute(
            "INSERT INTO ref.currencies (code, name, minor_units, source) VALUES ("
            f"{_sql(code)}, {_sql(name)}, {int(minor)}, {_sql(SOURCE)}) "
            "ON CONFLICT (code) DO NOTHING"
        )


def downgrade() -> None:
    # A code still referenced by any row raises foreign_key_violation; keep it.
    for code, _, _ in SEED_ROWS:
        op.execute(
            "DO $$ BEGIN "
            "DELETE FROM ref.currencies "
            f"WHERE code = {_sql(code)} AND source = {_sql(SOURCE)}; "
            "EXCEPTION WHEN foreign_key_violation THEN NULL; "
            "END $$"
        )


def _sql(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"
