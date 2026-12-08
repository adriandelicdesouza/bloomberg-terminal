"""Delayed quote snapshot from Yahoo Finance via yfinance (O15, non-commercial use).

Quotes are delayed and unofficial. Every stored row keeps ``source = "yahoo:yfinance"``
and the fetch time, and the UI labels them delayed. Nothing is invented: a failed or
empty fetch returns ``None`` and the caller shows the quote as unavailable.

Verified ``TERMS_CHECKED = 2026-12-08``: yfinance is on the approved list (O15); Adrian
confirmed the use is non-commercial (2026-12-08).
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

TERMS_CHECKED = "2026-12-08"
SOURCE = "yahoo:yfinance"


@dataclass(frozen=True)
class YahooQuote:
    symbol: str
    last: Decimal | None
    volume: Decimal | None
    currency: str | None
    fetched_at: dt.datetime


def _dec(value: object) -> Decimal | None:
    if value is None:
        return None
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return d if d.is_finite() else None


def fetch_quote(symbol: str) -> YahooQuote | None:
    """Return the latest delayed snapshot for ``symbol``, or ``None`` if none is available."""
    import yfinance  # imported here so the package imports without network libraries

    try:
        fast = yfinance.Ticker(symbol).fast_info
        last = _dec(getattr(fast, "last_price", None))
    except Exception:  # yfinance raises a variety of errors; treat all as unavailable
        return None
    if last is None or last <= 0:
        return None
    volume = _dec(getattr(fast, "last_volume", None))
    currency = getattr(fast, "currency", None)
    return YahooQuote(
        symbol=symbol,
        last=last,
        volume=volume,
        currency=str(currency).upper() if currency else None,
        fetched_at=dt.datetime.now(dt.timezone.utc),
    )
