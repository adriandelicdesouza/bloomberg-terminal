"""General delayed quote and market-cap snapshot via yfinance ``fast_info``.

Source: Yahoo Finance through yfinance. Unofficial and delayed. Terms risk accepted by
the
owner under D32 for personal, low-volume use; this adapter is throttled by ``DELAY_S``
between
calls and holds results in memory only. Every value carries its source and fetch time.

A symbol with no usable price comes back with ``last`` as None. It is never shown as
zero.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

TERMS_CHECKED = "2026-12-11"  # D32 governs this adapter; see its docstring.
SOURCE = "yfinance:fast_info"
DELAY_S = 1.0


@dataclass(frozen=True)
class QuoteSnapshot:
    symbol: str
    last: Decimal | None
    previous_close: Decimal | None
    market_cap: Decimal | None
    currency: str | None
    source: str
    fetched_at: dt.datetime


def _dec(raw: object) -> Decimal | None:
    if raw is None:
        return None
    try:
        d = Decimal(str(raw))
    except (InvalidOperation, ValueError):
        return None
    return d if d.is_finite() and d > 0 else None


def fetch_fast_info(symbol: str) -> dict | None:
    """Default backend: yfinance fast_info fields for one symbol, or None on any
    failure."""
    import yfinance  # imported here so the package imports without network libraries

    try:
        fast = yfinance.Ticker(symbol).fast_info
        return {
            "last_price": getattr(fast, "last_price", None),
            "previous_close": getattr(fast, "previous_close", None),
            "market_cap": getattr(fast, "market_cap", None),
            "currency": getattr(fast, "currency", None),
        }
    except Exception:  # yfinance raises many error types; all mean unavailable
        return None


def snapshot(
    symbol: str, fields: dict | None, now: dt.datetime | None = None
) -> QuoteSnapshot:
    """Turn fast_info fields into a snapshot. Missing or non-positive fields become
    None."""
    f = fields or {}
    currency = f.get("currency")
    return QuoteSnapshot(
        symbol=symbol,
        last=_dec(f.get("last_price")),
        previous_close=_dec(f.get("previous_close")),
        market_cap=_dec(f.get("market_cap")),
        currency=str(currency).upper() if currency else None,
        source=SOURCE,
        fetched_at=now or dt.datetime.now(dt.UTC),
    )
