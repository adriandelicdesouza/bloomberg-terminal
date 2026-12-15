"""Index, crypto and sector symbols for the MKT overview (#661).

Shared by the price job (which fetches their daily closes) and the overview route
(which builds the Indices and Sectors tables). Seeded into ``ref.instruments`` by
migration 0026. Sector rows are SPDR sector ETFs, so a sector return is the ETF's
return, labelled as such. Yahoo Finance supplies the closes (see the yfinance
adapter's terms note; the owner chose it for this use).
"""

from __future__ import annotations

# (display symbol, name, native currency, instrument kind)
INDEX_ROWS: tuple[tuple[str, str, str, str], ...] = (
    ("^GSPC", "S&P 500", "USD", "index"),
    ("^IXIC", "NASDAQ Composite", "USD", "index"),
    ("^GSPTSE", "S&P/TSX Composite", "CAD", "index"),
    ("BTC-USD", "Bitcoin (BTC-USD)", "USD", "crypto"),
)

# (ETF symbol, sector name)
SECTOR_ETFS: tuple[tuple[str, str], ...] = (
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

SECTOR_SYMBOLS = frozenset(s for s, _ in SECTOR_ETFS)
INDEX_SYMBOLS = frozenset(s for s, *_ in INDEX_ROWS)
