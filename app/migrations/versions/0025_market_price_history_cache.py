"""HEAT price history cache persisted in Postgres (latest stored daily closes).

``market.price_history_cache`` keeps the daily closes the API uses for the 1D, 1W and 1M
changes, so a restart serves them at once. Each row keeps its source and fetch time.
Rows are replaced per symbol on refresh.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0025"
down_revision: str | None = "0024"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE market.price_history_cache (
            symbol TEXT NOT NULL,
            trade_date DATE NOT NULL,
            close NUMERIC(20, 8) NOT NULL CHECK (close > 0),
            source TEXT NOT NULL,
            fetched_at TIMESTAMPTZ NOT NULL,
            PRIMARY KEY (symbol, trade_date)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE market.price_history_cache")
