"""Normalize user-typed index shorthands to Yahoo Finance symbols.

Only bare index names are mapped (e.g. "SPX" -> "^GSPC"). Anything else is returned
unchanged, so normal tickers (AAPL, XIU.TO, BTC-USD) and already-prefixed symbols
(^GSPC)
pass through as they were typed.
"""

INDEX_ALIASES = {
    "SPX": "^GSPC",
    "GSPC": "^GSPC",
    "NDX": "^NDX",
    "IXIC": "^IXIC",
    "COMP": "^IXIC",
    "DJI": "^DJI",
    "DJIA": "^DJI",
    "RUT": "^RUT",
    "VIX": "^VIX",
    "TSX": "^GSPTSE",
    "GSPTSE": "^GSPTSE",
}


def normalize_symbol(symbol: str) -> str:
    """Return the Yahoo symbol for a known index shorthand, else the input unchanged."""
    mapped = INDEX_ALIASES.get(symbol.strip().upper())
    return mapped if mapped is not None else symbol
