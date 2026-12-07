"""Causal regime tags from close prices only. Every value at bar t uses bars <= t.

Used as features only in a new, unfrozen stage (see docs/REGIME.md). Also usable for reporting
breakdowns, where the same causal definitions apply.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

ER_BARS = 20  # efficiency-ratio window: trend (near 1) vs chop (near 0)
VOL_BARS = 96  # realised-vol window (1 FX day of 15m bars)
VOL_LOOKBACK = 2000  # percentile of today's vol against the trailing ~3 months (causal)
ER_TREND = 0.30  # pre-registered threshold for "trending"


def efficiency_ratio(close: pd.Series, n: int = ER_BARS) -> pd.Series:
    net = (close - close.shift(n)).abs()
    path = close.diff().abs().rolling(n).sum()
    return net / path.replace(0, np.nan)


def vol_percentile(
    close: pd.Series, n: int = VOL_BARS, lookback: int = VOL_LOOKBACK
) -> pd.Series:
    """Percentile (0..1) of the current realised vol within the trailing `lookback` bars."""
    r = np.log(close).diff()
    vol = r.rolling(n).std()
    return vol.rolling(lookback, min_periods=lookback // 2).rank(pct=True)


def regimes(close: pd.Series) -> pd.DataFrame:
    er = efficiency_ratio(close)
    vp = vol_percentile(close)
    fast = close.ewm(span=20, adjust=False).mean()
    slow = close.rolling(200).mean()
    direction = np.sign(fast - slow).where(fast.notna() & slow.notna())
    trend = er >= ER_TREND
    label = pd.Series("range", index=close.index, dtype=object)
    label[trend & (direction > 0)] = "trend_up"
    label[trend & (direction < 0)] = "trend_down"
    label[(er.isna() | vp.isna())] = None
    return pd.DataFrame(
        {"er": er, "vol_pct": vp, "direction": direction, "regime": label}
    )
