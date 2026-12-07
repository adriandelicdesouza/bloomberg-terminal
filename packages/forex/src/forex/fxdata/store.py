"""Monthly 15-minute Parquet store built from 1-minute day files."""

from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd

from forex.paths import DATA_DIR

from . import dukascopy as dk

M15 = DATA_DIR / "m15"
AGG = {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}


def month_days(y: int, m: int) -> list[dt.date]:
    first = dt.date(y, m, 1)
    nxt = dt.date(y + (m == 12), m % 12 + 1, 1)
    return [first + dt.timedelta(days=i) for i in range((nxt - first).days)]


def build_month(y: int, m: int, log=print) -> dict | None:
    frames = []
    for d in month_days(y, m):
        try:
            df = dk.load_day(d)
        except Exception as e:  # corrupt file: drop it so it is refetched
            log(f"{d} unreadable ({e}); removing")
            dk.raw_path(d).unlink(missing_ok=True)
            continue
        if df is not None:
            frames.append(df)
    if not frames:
        return None
    m1 = pd.concat(frames).sort_index()
    m1 = m1[~m1.index.duplicated(keep="last")]
    m1 = m1[
        m1["volume"] > 0
    ]  # Dukascopy pads closed-market periods with flat zero-volume bars
    if m1.empty:
        return None
    bad = int(
        (
            (m1["low"] > np.minimum(m1["open"], m1["close"]))
            | (m1["high"] < np.maximum(m1["open"], m1["close"]))
        ).sum()
    )
    m15 = m1.resample("15min").agg(AGG).dropna(subset=["open"])
    M15.mkdir(parents=True, exist_ok=True)
    out = M15 / f"{y:04d}-{m:02d}.parquet"
    tmp = out.with_suffix(".tmp")
    m15.to_parquet(tmp)
    tmp.replace(out)
    return {
        "month": f"{y:04d}-{m:02d}",
        "m1_bars": len(m1),
        "m15_bars": len(m15),
        "ohlc_violations": bad,
    }


def load_m15() -> pd.DataFrame:
    files = sorted(M15.glob("*.parquet"))
    if not files:
        return pd.DataFrame(columns=list(AGG))
    df = pd.concat([pd.read_parquet(f) for f in files]).sort_index()
    return df[~df.index.duplicated(keep="last")]
