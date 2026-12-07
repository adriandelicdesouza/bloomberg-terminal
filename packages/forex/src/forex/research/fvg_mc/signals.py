"""Causal swing-reversal and fair-value-gap (FVG) signals.

Every value at bar t uses bars up to and including t. A swing pivot of order k is only known k bars after it
forms, so it first appears at bar pivot+k. The FVG rules match the Pine indicator: a bullish gap is low[t] > high[t-2],
a bearish gap is high[t] < low[t-2], and a gap must be at least min_atr * ATR to count.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    prev = df["close"].shift(1)
    tr = pd.concat(
        [df["high"] - df["low"], (df["high"] - prev).abs(), (df["low"] - prev).abs()],
        axis=1,
    ).max(axis=1)
    return tr.rolling(n, min_periods=n).mean()


def confirmed_swings(df: pd.DataFrame, k: int = 3) -> pd.Series:
    """+1 on the bar where a swing low is confirmed, -1 where a swing high is confirmed, 0 otherwise."""
    w = 2 * k + 1
    is_low = df["low"] == df["low"].rolling(w, center=True).min()
    is_high = df["high"] == df["high"].rolling(w, center=True).max()
    out = pd.Series(0, index=df.index, dtype=int)
    out[is_high.shift(k, fill_value=False).astype(bool).to_numpy()] = -1
    out[is_low.shift(k, fill_value=False).astype(bool).to_numpy()] = 1
    return out


def last_pivot(sw: pd.Series) -> pd.Series:
    """Direction of the most recent confirmed swing: +1 after a swing low, -1 after a swing high, 0 before any."""
    return sw.replace(0, np.nan).ffill().fillna(0).astype(int)


def fvg_state(
    df: pd.DataFrame, min_atr: float = 0.25, lookback: int = 96, atr_len: int = 14
) -> pd.Series:
    """Direction of the newest FVG that is unfilled and at most `lookback` bars old: +1 bullish, -1 bearish, 0 none.

    A gap fills when price trades back to its near edge: bullish when low <= bottom, bearish when high >= top.
    """
    hi = df["high"].to_numpy(dtype=float)
    lo = df["low"].to_numpy(dtype=float)
    a = atr(df, atr_len).to_numpy(dtype=float)
    out = np.zeros(len(df), dtype=int)
    active: list[list[float]] = []  # [direction, bottom, top, created_bar]
    for t in range(2, len(df)):
        still = []
        for d, bot, top, born in active:
            filled = (lo[t] <= bot) if d > 0 else (hi[t] >= top)
            if not filled and t - born <= lookback:
                still.append([d, bot, top, born])
        active = still
        if np.isfinite(a[t]):
            if lo[t] > hi[t - 2] and lo[t] - hi[t - 2] >= min_atr * a[t]:
                active.append([1, hi[t - 2], lo[t], t])
            elif hi[t] < lo[t - 2] and lo[t - 2] - hi[t] >= min_atr * a[t]:
                active.append([-1, hi[t], lo[t - 2], t])
        out[t] = int(active[-1][0]) if active else 0
    return pd.Series(out, index=df.index)


def state(
    df: pd.DataFrame,
    k: int = 3,
    atr_len: int = 14,
    min_atr: float = 0.25,
    lookback: int = 96,
) -> pd.Series:
    """Joint state 0..8 = (last pivot + 1) * 3 + (newest unfilled FVG + 1)."""
    piv = last_pivot(confirmed_swings(df, k))
    fvg = fvg_state(df, min_atr, lookback, atr_len)
    return ((piv + 1) * 3 + (fvg + 1)).astype(int)
