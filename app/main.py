"""forex-research web app: EUR/USD candles + EMA/SMA overlays."""
from __future__ import annotations

import datetime as dt
import json
import time
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from fxdata import store
from research import summary as RS
from research import ledger as RL

ROOT = Path(__file__).resolve().parent.parent
STATIC = Path(__file__).resolve().parent / "static"
EPOCH = pd.Timestamp("1970-01-01", tz="UTC")
AGG = store.AGG
TFS = {"15m": None, "1h": "1h", "4h": "4h", "1d": "1D"}

app = FastAPI(title="forex-research")
_cache: dict = {"key": None, "m15": None, "tf": {}}
_prog: dict = {"at": 0.0, "val": {"done": 0, "total": 0}}
HISTORY_START = dt.date(2016, 1, 1)


def base() -> pd.DataFrame:
    files = sorted(store.M15.glob("*.parquet"))
    key = tuple((f.name, f.stat().st_mtime_ns) for f in files)
    if key != _cache["key"]:
        _cache.update(key=key, m15=store.load_m15(), tf={})
    return _cache["m15"]


def fx_daily(df: pd.DataFrame) -> pd.DataFrame:
    """FX day bars: 17:00 New York to 17:00 New York, labelled by their opening time (UTC index).

    pandas ignores `offset` for day resampling on a tz-aware index, so resample on New York
    wall-clock time (naive) and localise the 17:00 labels afterwards.
    """
    wall = df.tz_convert("America/New_York").tz_localize(None)
    out = wall.resample("1D", offset="17h").agg(AGG).dropna(subset=["open"])
    out.index = out.index.tz_localize("America/New_York", nonexistent="shift_forward", ambiguous="NaT")
    return out[out.index.notna()].tz_convert("UTC")


def frame(tf: str) -> pd.DataFrame:
    df = base()
    if tf not in _cache["tf"]:
        if tf == "15m" or df.empty:
            out = df
        elif tf == "1d":
            out = fx_daily(df)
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


def progress() -> dict:
    """Backfill progress: day files fetched (data or confirmed empty) out of expected non-Saturday days."""
    if time.time() - _prog["at"] > 30:
        raw = ROOT / "data" / "raw"
        done = sum(1 for _ in raw.rglob("*.bi5")) + sum(1 for _ in raw.rglob("*.empty")) if raw.exists() else 0
        today = dt.datetime.now(dt.timezone.utc).date()
        total = sum(1 for i in range((today - HISTORY_START).days + 1) if (HISTORY_START + dt.timedelta(days=i)).weekday() != 5)
        _prog.update(at=time.time(), val={"done": done, "total": total})
    return _prog["val"]


@app.get("/api/meta")
def meta():
    df = base()
    if df.empty:
        return {"bars": 0, "progress": progress()}
    return {"bars": len(df), "first": df.index.min().isoformat(), "last": df.index.max().isoformat(), "progress": progress()}


@app.get("/api/status")
def status():
    p = ROOT / "logs" / "status.json"
    return json.loads(p.read_text()) if p.exists() else {"ok": None}


@app.get("/api/candles")
def candles(tf: str = "15m", limit: int = Query(1500, ge=10, le=20000), ema: str = "", sma: str = "", before: int | None = None):
    if tf not in TFS:
        raise HTTPException(400, f"tf must be one of {list(TFS)}")
    df = frame(tf)
    if df.empty:
        return {"candles": [], "ema": {}, "sma": {}}
    sel = df if before is None else df[df.index < pd.Timestamp(before, unit="s", tz="UTC")]
    tail = sel.tail(limit)
    if tail.empty:
        return {"tf": tf, "candles": [], "ema": {}, "sma": {}, "more": False}
    out = {
        "tf": tf,
        "more": len(sel) > len(tail),
        "candles": [
            {"time": t, "open": o, "high": h, "low": l, "close": c}
            for t, o, h, l, c in zip(ts(tail.index), tail["open"], tail["high"], tail["low"], tail["close"])
        ],
        "ema": {str(n): line(df["close"].ewm(span=n, adjust=False).mean(), tail.index) for n in periods(ema)},
        "sma": {str(n): line(df["close"].rolling(n).mean(), tail.index) for n in periods(sma)},
    }
    return out


@app.get("/api/research")
def research():
    cfg = json.loads((ROOT / "config" / "stage1.json").read_text())
    return RS.summarize(cfg, RL.DEFAULT)


@app.get("/research")
def research_page():
    return FileResponse(STATIC / "research.html")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
