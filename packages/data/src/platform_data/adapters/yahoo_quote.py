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


@dataclass(frozen=True)
class FundProfile:
    """ETF facts Yahoo returns. A field Yahoo omits is ``None``; nothing is derived
    from another source or guessed. Fractions (0.0003 = 0.03%) are Decimals."""

    symbol: str
    fetched_at: dt.datetime
    expense_ratio: Decimal | None = None
    aum: Decimal | None = None
    nav: Decimal | None = None
    last_price: Decimal | None = None
    premium_discount: Decimal | None = None
    distribution_yield: Decimal | None = None
    category: str | None = None
    fund_family: str | None = None
    benchmark_index: str | None = None
    top_holdings: tuple[tuple[str, str | None, Decimal], ...] = ()
    sector_weights: tuple[tuple[str, Decimal], ...] = ()


def premium_discount(last: Decimal | None, nav: Decimal | None) -> Decimal | None:
    """(last - NAV) / NAV as a fraction, or None when either input is missing."""
    if last is None or nav is None or nav <= 0:
        return None
    return (last - nav) / nav


def parse_fund(
    symbol: str,
    info: dict,
    top_holdings: list[tuple[str, str | None, object]],
    sector_weights: dict[str, object],
    fetched_at: dt.datetime,
) -> FundProfile | None:
    """Build a ``FundProfile`` from Yahoo ``info`` and fund data; None if not a fund.

    Expense ratio: ``annualReportExpenseRatio`` is a fraction; ``netExpenseRatio`` is in
    percent, so it is divided by 100. Only one is used, the annual report figure first.
    """
    if str(info.get("quoteType", "")).upper() != "ETF":
        return None
    expense = _dec(info.get("annualReportExpenseRatio"))
    if expense is None:
        net = _dec(info.get("netExpenseRatio"))
        expense = net / 100 if net is not None else None
    nav = _dec(info.get("navPrice"))
    last = _dec(info.get("regularMarketPrice") or info.get("currentPrice"))
    holdings = tuple(
        (str(sym), str(name) if name else None, w)
        for sym, name, raw in top_holdings
        if (w := _dec(raw)) is not None
    )
    sectors = tuple(
        (str(k), w) for k, raw in sector_weights.items() if (w := _dec(raw)) is not None
    )
    return FundProfile(
        symbol=symbol,
        fetched_at=fetched_at,
        expense_ratio=expense,
        aum=_dec(info.get("totalAssets")),
        nav=nav,
        last_price=last,
        premium_discount=premium_discount(last, nav),
        distribution_yield=_dec(info.get("yield")),
        category=str(info["category"]) if info.get("category") else None,
        fund_family=str(info["fundFamily"]) if info.get("fundFamily") else None,
        benchmark_index=None,  # Yahoo has no benchmark field: shown as unavailable
        top_holdings=holdings,
        sector_weights=sectors,
    )


def lookup_fund(symbol: str) -> FundProfile | None:
    """Yahoo fund facts for an ETF ``symbol``, or None when unknown or not an ETF."""
    import yfinance

    sym = symbol.strip().upper()
    try:
        ticker = yfinance.Ticker(sym)
        info = ticker.info or {}
    except Exception:  # yfinance raises a variety of errors; treat all as unknown
        return None
    holdings: list[tuple[str, str | None, object]] = []
    sectors: dict[str, object] = {}
    try:
        data = ticker.funds_data
        top = data.top_holdings
        if top is not None and len(top):
            for idx, row in top.iterrows():
                holdings.append((idx, row.get("Name"), row.get("Holding Percent")))
        sectors = dict(data.sector_weightings or {})
    except Exception:  # fund data is optional; missing means unavailable
        pass
    return parse_fund(sym, info, holdings, sectors, dt.datetime.now(dt.UTC))
