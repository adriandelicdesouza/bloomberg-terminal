"""Index, crypto and sector instruments for the MKT overview (#661).

Adds the ``index`` and ``crypto`` instrument kinds, then seeds the S&P 500, NASDAQ
Composite, S&P/TSX Composite and Bitcoin (BTC-USD) rows and the eleven SPDR sector
ETFs. The price job fetches their daily closes from the Yahoo adapter. Each row is
added only when missing; no existing row is changed.

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-14

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KINDS = ("equity", "etf", "option", "bond", "fx_pair", "cash", "index", "crypto")

INDEX_ROWS = (
    ("^GSPC", "S&P 500", "USD", "index"),
    ("^IXIC", "NASDAQ Composite", "USD", "index"),
    ("^GSPTSE", "S&P/TSX Composite", "CAD", "index"),
    ("BTC-USD", "Bitcoin (BTC-USD)", "USD", "crypto"),
)

SECTOR_ETFS = (
    ("XLK", "Technology"),
    ("XLF", "Financials"),
    ("XLV", "Health Care"),
    ("XLE", "Energy"),
    ("XLY", "Consumer Discretionary"),
    ("XLP", "Consumer Staples"),
    ("XLI", "Industrials"),
    ("XLB", "Materials"),
    ("XLU", "Utilities"),
    ("XLRE", "Real Estate"),
    ("XLC", "Communication Services"),
)


def _replace_kind_check(kinds: tuple[str, ...]) -> None:
    """Swap the instrument kind check for one listing ``kinds``.

    The constraint is found by its definition, because its name depends on the
    naming convention the baseline migration ran under.
    """
    op.execute(
        """
        DO $$
        DECLARE c text;
        BEGIN
            SELECT conname INTO c FROM pg_constraint
            WHERE conrelid = 'ref.instruments'::regclass AND contype = 'c'
              AND pg_get_constraintdef(oid) LIKE '%fx_pair%';
            EXECUTE format('ALTER TABLE ref.instruments DROP CONSTRAINT %I', c);
        END $$;
        """
    )
    listed = ", ".join(f"'{k}'" for k in kinds)
    op.execute(
        "ALTER TABLE ref.instruments ADD CONSTRAINT ck_instruments_kind "
        f"CHECK (kind IN ({listed}))"
    )


def upgrade() -> None:
    _replace_kind_check(KINDS)
    for symbol, name, currency, kind in INDEX_ROWS:
        _seed(symbol, name, currency, kind)
    for symbol, sector in SECTOR_ETFS:
        _seed(symbol, f"{sector} sector SPDR ETF", "USD", "etf")


def _seed(symbol: str, name: str, currency: str, kind: str) -> None:
    op.execute(
        f"""
        INSERT INTO ref.instruments
            (kind, display_symbol, name, native_currency, is_active, source)
        SELECT '{kind}', '{symbol}', '{name}', '{currency}', true,
               'market overview seed (0026)'
        WHERE NOT EXISTS (
            SELECT 1 FROM ref.instruments WHERE display_symbol = '{symbol}'
        )
        """
    )


def downgrade() -> None:
    # Seeded rows are removed only if nothing references them.
    for symbol, *_ in INDEX_ROWS:
        op.execute(_unused_delete(symbol))
    for symbol, _ in SECTOR_ETFS:
        op.execute(_unused_delete(symbol))
    _replace_kind_check(KINDS[:6])


def _unused_delete(symbol: str) -> str:
    return f"""
        DELETE FROM ref.instruments i
        WHERE i.display_symbol = '{symbol}'
          AND i.source = 'market overview seed (0026)'
          AND NOT EXISTS (
              SELECT 1 FROM market.prices_daily p WHERE p.instrument_id = i.id
          )
          AND NOT EXISTS (SELECT 1 FROM pf.trades t WHERE t.instrument_id = i.id)
          AND NOT EXISTS (SELECT 1 FROM pf.watchlist w WHERE w.instrument_id = i.id)
        """
