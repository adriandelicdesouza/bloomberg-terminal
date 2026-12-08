"""Delayed quote snapshot from Yahoo Finance via yfinance (O15, non-commercial use).

Quotes are delayed and unofficial. Every stored row keeps ``source = "yahoo:yfinance"``
and the fetch time, and the UI labels them delayed. Nothing is invented: a failed or
empty fetch returns ``None`` and the caller shows the quote as unavailable.

Verified ``TERMS_CHECKED = 2026-12-08``: yfinance is on the approved list (O15); Adrian
confirmed the use is non-commercial (2026-12-08).
"""

from __future__ import annotations

import datetime as dt
import re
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
    """Return the latest delayed snapshot for ``symbol``, or ``None`` if unavailable."""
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
        fetched_at=dt.datetime.now(dt.UTC),
    )


@dataclass(frozen=True)
class YahooSecurity:
    symbol: str
    name: str
    currency: str | None


_TICKER_CHARS = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,14}$")


def lookup_security(symbol: str) -> YahooSecurity | None:
    """Return name and currency for ``symbol`` if Yahoo has a live price for it.

    Only a symbol with a current price counts as existing, so a typo never becomes
    an instrument. Returns ``None`` when the symbol is malformed or unknown.
    """
    import yfinance

    sym = symbol.strip().upper()
    if not _TICKER_CHARS.match(sym):
        return None
    try:
        ticker = yfinance.Ticker(sym)
        if _dec(getattr(ticker.fast_info, "last_price", None)) is None:
            return None
        info = ticker.info or {}
    except Exception:  # yfinance raises a variety of errors; treat all as unknown
        return None
    name = info.get("longName") or info.get("shortName")
    if not name:
        return None
    currency = getattr(ticker.fast_info, "currency", None)
    return YahooSecurity(
        symbol=sym,
        name=str(name),
        currency=str(currency).upper() if currency else None,
    )


PROFILE_FIELDS = {
    "sector": "sector",
    "industry": "industry",
    "exchange": "fullExchangeName",
    "currency": "currency",
    "employees": "fullTimeEmployees",
    "description": "longBusinessSummary",
    "website": "website",
}


def lookup_profile(symbol: str) -> dict[str, str] | None:
    """Return the company profile fields Yahoo has for ``symbol``, or ``None``.

    Only fields Yahoo actually returns are included; the caller shows the rest as
    unavailable. Fiscal year end is returned as a date when Yahoo gives one.
    """
    import yfinance

    try:
        info = yfinance.Ticker(symbol.strip().upper()).info or {}
    except Exception:  # yfinance raises a variety of errors; treat all as unknown
        return None
    if not info:
        return None
    out: dict[str, str] = {}
    for field, key in PROFILE_FIELDS.items():
        value = info.get(key)
        if value not in (None, ""):
            out[field] = str(value)
    fye = info.get("lastFiscalYearEnd")
    if isinstance(fye, int | float) and fye > 0:
        out["fiscal_year_end"] = (
            dt.datetime.fromtimestamp(fye, dt.UTC).date().isoformat()
        )
    return out or None


def lookup_beta(symbol: str) -> Decimal | None:
    """Yahoo's raw 5-year monthly beta for ``symbol``, or ``None`` if it has none.

    Unofficial and delayed like the quote. The caller labels it as such and applies its
    own adjustment; nothing is substituted here.
    """
    import yfinance

    try:
        info = yfinance.Ticker(symbol.strip().upper()).info or {}
    except Exception:  # yfinance raises a variety of errors; treat all as unknown
        return None
    beta = _dec(info.get("beta"))
    return beta if beta is not None and beta > 0 else None
