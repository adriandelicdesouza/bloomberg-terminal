"""Trailing dividend yield with its source and date (#29).

Two sources, one definition (trailing 12-month cash dividends per share / current
price):

- from_info(): Yahoo `Ticker.info` (trailingAnnualDividendRate, else
trailingAnnualDividendYield).
  Used where `info` is already loaded (the stock page), so no extra request is made.
- trailing_dividend_yield(): Yahoo dividend history summed over the last 365 days. Used
where
  only a ticker and a price are known (options lab, valuation engine).

A company with no dividends in the last year gets value 0.0 with a source, which is a
fact, not an
assumption. None means the yield could not be determined; callers then say "assumed 0".
"""

from __future__ import annotations

import logging
import math
import time
from datetime import UTC, date, datetime, timedelta

log = logging.getLogger("terminal")

_CACHE: dict[str, tuple[float, dict | None]] = {}
_TTL = 12 * 3600


def from_info(info: dict, price: float | None) -> dict | None:
    """Trailing yield (fraction) from Yahoo info, or None when not reported."""
    as_of = date.today().isoformat()
    ex = info.get("exDividendDate")
    ex_date = None
    if isinstance(ex, (int, float)) and ex > 0:
        try:
            ex_date = datetime.fromtimestamp(ex, tz=UTC).date().isoformat()
        except (OverflowError, OSError, ValueError):
            ex_date = None
    rate = info.get("trailingAnnualDividendRate")
    if rate is not None and price:
        try:
            r = float(rate)
            if math.isfinite(r) and r >= 0:
                return {
                    "value": r / float(price),
                    "source": "Yahoo trailing 12m dividends / price",
                    "dividend_per_share": r,
                    "as_of": as_of,
                    "ex_dividend_date": ex_date,
                }
        except (TypeError, ValueError):
            pass
    y = info.get("trailingAnnualDividendYield")
    if y is not None:
        try:
            yv = float(y)
            if math.isfinite(yv) and 0 <= yv < 1:
                return {
                    "value": yv,
                    "source": "Yahoo trailingAnnualDividendYield",
                    "as_of": as_of,
                    "ex_dividend_date": ex_date,
                }
        except (TypeError, ValueError):
            pass
    return None


def from_history(dividends, price: float, today: date | None = None) -> dict | None:
    """Trailing yield from a dividend history (pandas Series of cash amounts indexed by
    date)."""
    if price is None or not math.isfinite(price) or price <= 0:
        return None
    today = today or date.today()
    start = today - timedelta(days=365)
    paid = []
    for idx, amount in dividends.items():
        d = idx.date() if hasattr(idx, "date") else idx
        if (
            start < d <= today
            and amount is not None
            and math.isfinite(float(amount))
            and float(amount) > 0
        ):
            paid.append((d, float(amount)))
    total = sum(a for _, a in paid)
    last = max((d for d, _ in paid), default=None)
    return {
        "value": total / price,
        "dividend_per_share": total,
        "payments": len(paid),
        "source": (
            "Yahoo dividend history, last 12 months"
            if paid
            else "Yahoo dividend history: no dividends in the last 12 months"
        ),
        "as_of": today.isoformat(),
        "last_payment": last.isoformat() if last else None,
    }


def trailing_dividend_yield(ticker: str, price: float | None = None) -> dict | None:
    """Trailing 12-month dividend yield for a ticker, cached 12 hours. None when it
    cannot be found."""
    key = ticker.upper()
    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < _TTL and price is None:
        return hit[1]
    try:
        import yfinance as yf

        t = yf.Ticker(key)
        if price is None:
            price = float(t.fast_info["lastPrice"])
        out = from_history(t.dividends, float(price))
    except Exception as exc:  # provider failure: unknown, not zero
        log.warning(f"dividend history failed for {key}: {exc}")
        out = None
    _CACHE[key] = (time.time(), out)
    return out
