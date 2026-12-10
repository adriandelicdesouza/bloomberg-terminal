"""Dukascopy EUR/USD 1-minute BID candle downloader and parser (UTC day files)."""

from __future__ import annotations

import datetime as dt
import lzma
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

from forex.paths import DATA_DIR, PKG_ROOT

ROOT = PKG_ROOT

RAW = DATA_DIR / "raw"
BASE = "https://datafeed.dukascopy.com/datafeed/EURUSD"
SCALE = 100000.0
FINAL_AFTER_DAYS = 3  # days older than this are immutable and cached forever
THROTTLE = 5.0  # seconds after each download; the provider throttles (#142)
DTYPE = np.dtype(
    [("t", ">u4"), ("o", ">u4"), ("c", ">u4"), ("l", ">u4"), ("h", ">u4"), ("v", ">f4")]
)


def raw_path(d: dt.date) -> Path:
    return RAW / f"{d:%Y}" / f"{d:%m}" / f"{d:%Y-%m-%d}.bi5"


def url(d: dt.date) -> str:
    # Dukascopy months are zero-based in the URL
    return f"{BASE}/{d.year}/{d.month - 1:02d}/{d.day:02d}/BID_candles_min_1.bi5"


def is_final(d: dt.date) -> bool:
    return (dt.datetime.now(dt.UTC).date() - d).days > FINAL_AFTER_DAYS


def _mark_empty(p: Path, empty: Path, final: bool) -> str:
    if final and not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        empty.touch()
    return "empty"


# After a 429 or 503 the provider is asking us to slow down: no further requests for this long.
COOLDOWN_S = 600.0
_cooldown_until = 0.0


def fetch_day(d: dt.date, force: bool = False, log=print) -> str:
    """Download one UTC day. Returns cached | ok | empty | failed | deferred.

    deferred: the provider is throttling (429/503), so the day is left for a later run.
    """
    global _cooldown_until
    p = raw_path(d)
    empty = p.with_suffix(".empty")
    final = is_final(d)
    if not force and final and (p.exists() or empty.exists()):
        return "cached"
    if time.monotonic() < _cooldown_until:
        return "deferred"
    delay = 5.0
    for _ in range(
        5 if final else 2
    ):  # a failed day is retried in a later pass, not stalled on
        try:
            req = urllib.request.Request(
                url(d), headers={"User-Agent": "Mozilla/5.0 forex-research"}
            )
            with urllib.request.urlopen(req, timeout=45) as r:
                data = r.read()
            time.sleep(THROTTLE)
            if not data:
                return _mark_empty(p, empty, final)
            lzma.decompress(data)  # validate before saving
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            tmp.write_bytes(data)
            tmp.replace(p)
            empty.unlink(missing_ok=True)
            return "ok"
        except urllib.error.HTTPError as e:
            if e.code == 404:
                time.sleep(THROTTLE)
                return _mark_empty(p, empty, final)
            if e.code in (429, 503):
                _cooldown_until = time.monotonic() + COOLDOWN_S
                log(f"{d} HTTP {e.code}; backing off {COOLDOWN_S:.0f}s, deferred")
                return "deferred"
            log(f"{d} HTTP {e.code}; retry in {delay:.0f}s")
        except (urllib.error.URLError, TimeoutError, OSError, lzma.LZMAError) as e:
            log(f"{d} {type(e).__name__}: {e}; retry in {delay:.0f}s")
        time.sleep(delay)
        delay = min(delay * 2, 60)
    return "failed"


def load_day(d: dt.date) -> pd.DataFrame | None:
    p = raw_path(d)
    if not p.exists():
        return None
    raw = lzma.decompress(p.read_bytes())
    a = np.frombuffer(raw[: len(raw) // 24 * 24], dtype=DTYPE)
    if a.size == 0:
        return None
    base = pd.Timestamp(d.isoformat(), tz="UTC")
    idx = base + pd.to_timedelta(a["t"].astype("int64"), unit="s")
    df = pd.DataFrame(
        {
            "open": a["o"] / SCALE,
            "high": a["h"] / SCALE,
            "low": a["l"] / SCALE,
            "close": a["c"] / SCALE,
            "volume": a["v"].astype("float64"),
        },
        index=idx,
    )
    df.index.name = "time"
    return df
