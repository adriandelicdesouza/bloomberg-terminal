"""Causal binary conditions: value at bar t uses only data up to and including bar t."""

from __future__ import annotations

import numpy as np
import pandas as pd

BAR_MIN = 15
HORIZON_BARS = {"15m": 1, "1h": 4, "4h": 16, "1d": 96}


def conditions(
    close: pd.Series,
    ema_periods=(20, 50, 100),
    sma_periods=(50, 200),
    slope_lag: int = 5,
) -> pd.DataFrame:
    out: dict[str, pd.Series] = {}
    emas = {n: close.ewm(span=n, adjust=False).mean() for n in ema_periods}
    smas = {n: close.rolling(n).mean() for n in sma_periods}
    for n, e in emas.items():
        out[f"close>ema{n}"] = close > e
        out[f"ema{n}_rising"] = e > e.shift(slope_lag)
    for n, s in smas.items():
        out[f"close>sma{n}"] = close > s
        out[f"sma{n}_rising"] = s > s.shift(slope_lag)
    for a, b in zip(sorted(emas), sorted(emas)[1:], strict=False):
        out[f"ema{a}>ema{b}"] = emas[a] > emas[b]
    for a, b in zip(sorted(smas), sorted(smas)[1:], strict=False):
        out[f"sma{a}>sma{b}"] = smas[a] > smas[b]
    df = pd.DataFrame(out).astype(float)
    warm = 3 * max(list(ema_periods) + list(sma_periods)) + slope_lag
    df.iloc[:warm] = np.nan
    return df


def forward_log_return(close: pd.Series, h: int) -> pd.Series:
    """log(close[t+h]/close[t]); NaN when the h bars do not span exactly h*15min (gaps, weekends)."""
    t = pd.Series(close.index, index=close.index)
    ok = (t.shift(-h) - t) == pd.Timedelta(minutes=BAR_MIN * h)
    return np.log(close.shift(-h) / close).where(ok)
