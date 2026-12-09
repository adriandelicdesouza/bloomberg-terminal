"""Benchmark instruments SPY and QQQ, so the price job fetches them.

The price job's universe includes the benchmarks by display symbol, but neither was a
row in ref.instruments, so beta and benchmark comparisons had no prices. Both are ETFs
in USD. Added only when missing; no existing row is changed.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-09

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BENCHMARKS = (
    ("SPY", "SPDR S&P 500 ETF Trust"),
    ("QQQ", "Invesco QQQ Trust"),
)


def upgrade() -> None:
    for symbol, name in BENCHMARKS:
        op.execute(
            f"""
            INSERT INTO ref.instruments
                (kind, display_symbol, name, native_currency, is_active, source)
            SELECT 'etf', '{symbol}', '{name}', 'USD', true, 'benchmark seed (0016)'
            WHERE NOT EXISTS (
                SELECT 1 FROM ref.instruments WHERE display_symbol = '{symbol}'
            )
            """
        )


def downgrade() -> None:
    # Only the seeded rows, and only if nothing refers to them.
    for symbol, _name in BENCHMARKS:
        op.execute(
            f"""
            DELETE FROM ref.instruments i
            WHERE i.display_symbol = '{symbol}'
              AND i.source = 'benchmark seed (0016)'
              AND NOT EXISTS (
                SELECT 1 FROM market.prices_daily p WHERE p.instrument_id = i.id
              )
            """
        )
