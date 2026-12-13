"""HEAT market cache persisted in Postgres (latest good values, not history).

``market.index_constituent`` holds the S&P 500 list per index and
``market.quote_snapshot`` holds the latest quote and market cap per symbol. The API and
the worker write them; the API reads them on start so HEAT draws at once after a
restart. Every row keeps its source and fetch time. Rows are replaced on refresh.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0024"
down_revision: str | None = "0023"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE market.index_constituent (
            index_name TEXT NOT NULL,
            symbol TEXT NOT NULL,
            yahoo_symbol TEXT NOT NULL,
            name TEXT NOT NULL DEFAULT '',
            sector TEXT,
            source TEXT NOT NULL,
            fetched_at TIMESTAMPTZ NOT NULL,
            PRIMARY KEY (index_name, symbol)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE market.quote_snapshot (
            symbol TEXT PRIMARY KEY,
            last NUMERIC(20, 8) CHECK (last IS NULL OR last > 0),
            previous_close NUMERIC(20, 8)
            CHECK (previous_close IS NULL OR previous_close > 0),
            market_cap NUMERIC(24, 4)
            CHECK (market_cap IS NULL OR market_cap > 0),
            currency TEXT,
            source TEXT NOT NULL,
            fetched_at TIMESTAMPTZ NOT NULL
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE market.quote_snapshot")
    op.execute("DROP TABLE market.index_constituent")
