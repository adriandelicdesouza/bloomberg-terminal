"""Batched daily closes for HEAT period changes (1D, 1W, 1M) via yfinance ``download``.

One batched call covers many symbols, so the first load takes seconds rather
than one request per name. Yahoo / yfinance are unofficial and delayed: terms
risk accepted under D32, personal low-volume use. A symbol with too little
history gets None, never zero.

TERMS_CHECKED = "2026-12-11" records the D32 decision; the terms text is in yf.py.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from decimal import Decimal, InvalidOperation

TERMS_CHECKED = "2026-12-11"
SOURCE = "yfinance:download"
HISTORY_PERIOD = "3mo"
# Trading days back from the last close to the base close for each period.
PERIOD_BACK = {"1D": 1, "1W": 5, "1M": 21}
PCT = Decimal("0.01")


def fetch_closes_batch(
    symbols: Sequence[str],
) -> dict[str, list[tuple[dt.date, Decimal]]]:
    """Daily closes, oldest first, per symbol. Failures are omitted."""
    import yfinance  # imported here so the package imports without network libraries

    if not symbols:
        return {}
    try:
        frame = yfinance.download(
            list(symbols),
            period=HISTORY_PERIOD,
            interval="1d",
            group_by="ticker",
            auto_adjust=False,
            progress=False,
            threads=True,
        )
    except Exception:  # network or library errors mean unavailable, not zero
        return {}
    out: dict[str, list[tuple[dt.date, Decimal]]] = {}
    for sym in symbols:
        try:
            closes = frame[sym]["Close"].dropna()
        except (KeyError, TypeError):
            continue
        rows = []
        for ts, raw in closes.items():
            d = _dec(raw)
            if d is not None:
                rows.append((ts.date(), d))
        if rows:
            out[sym] = rows
    return out


def _dec(raw: object) -> Decimal | None:
    try:
        d = Decimal(str(raw))
    except (InvalidOperation, ValueError):
        return None
    return d if d.is_finite() and d > 0 else None


def period_change(closes: Sequence[Decimal], period: str) -> Decimal | None:
    """Percent change from base close to last close, or None if history is short."""
    back = PERIOD_BACK[period]
    if len(closes) <= back:
        return None
    last, base = closes[-1], closes[-1 - back]
    return ((last / base - 1) * 100).quantize(PCT)
