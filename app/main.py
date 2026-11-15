"""forex-research web app: EUR/USD candles + EMA/SMA overlays."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from fxdata import store

ROOT = Path(__file__).resolve().parent.parent
STATIC = Path(__file__).resolve().parent / "static"
EPOCH = pd.Timestamp("1970-01-01", tz="UTC")
AGG = store.AGG
TFS = {"15m": None, "1h": "1h", "4h": "4h", "1d": "1D"}

app = FastAPI(title="forex-research")
_cache: dict = {"key": None, "m15": None, "tf": {}}


def base() -> pd.DataFrame:
    files = sorted(store.M15.glob("*.parquet"))
    key = tuple((f.name, f.stat().st_mtime_ns) for f in files)
    if key != _cache["key"]:
        _cache.update(key=key, m15=store.load_m15(), tf={})
    return _cache["m15"]


def frame(tf: str) -> pd.DataFrame:
    df = base()
    if tf not in _cache["tf"]:
        if tf == "15m" or df.empty:
            out = df
        elif tf == "1d":  # FX day: 17:00 New York to 17:00 New York
            ny = df.tz_convert("America/New_York")
            out = ny.resample("1D", offset="17h").agg(AGG).dropna(subset=["open"]).tz_convert("UTC")
        else:
            out = df.resample(TFS[tf]).agg(AGG).dropna(subset=["open"])
        _cache["tf"][tf] = out
    return _cache["tf"][tf]


def ts(idx: pd.DatetimeIndex) -> list[int]:
    return ((idx - EPOCH) // pd.Timedelta(seconds=1)).tolist()


def periods(s: str) -> list[int]:
    try:
        vals = [int(x) for x in s.split(",") if x.strip()]
    except ValueError:
        raise HTTPException(400, "periods must be comma-separated integers")
    if len(vals) > 8 or any(v < 1 or v > 1000 for v in vals):
        raise HTTPException(400, "up to 8 periods, each 1..1000")
    return vals


def line(series: pd.Series, tail_idx: pd.DatetimeIndex) -> list[dict]:
    s = series.reindex(tail_idx).dropna()
    return [{"time": t, "value": round(float(v), 6)} for t, v in zip(ts(s.index), s.tolist())]


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/api/meta")
def meta():
    df = base()
    if df.empty:
        return {"bars": 0}
    return {"bars": len(df), "first": df.index.min().isoformat(), "last": df.index.max().isoformat()}


@app.get("/api/status")
def status():
    p = ROOT / "logs" / "status.json"
    return json.loads(p.read_text()) if p.exists() else {"ok": None}


@app.get("/api/candles")
def candles(tf: str = "15m", limit: int = Query(1500, ge=10, le=20000), ema: str = "", sma: str = ""):
    if tf not in TFS:
        raise HTTPException(400, f"tf must be one of {list(TFS)}")
    df = frame(tf)
    if df.empty:
        return {"candles": [], "ema": {}, "sma": {}}
    tail = df.tail(limit)
    out = {
        "tf": tf,
        "candles": [
            {"time": t, "open": o, "high": h, "low": l, "close": c}
            for t, o, h, l, c in zip(ts(tail.index), tail["open"], tail["high"], tail["low"], tail["close"])
        ],
        "ema": {str(n): line(df["close"].ewm(span=n, adjust=False).mean(), tail.index) for n in periods(ema)},
        "sma": {str(n): line(df["close"].rolling(n).mean(), tail.index) for n in periods(sma)},
    }
    return out


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
