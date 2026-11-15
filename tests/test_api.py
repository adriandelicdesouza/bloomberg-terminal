import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from app import main
from fxdata import store


def make(tmp_path, monkeypatch, n=3000):
    idx = pd.date_range("2026-01-05", periods=n, freq="15min", tz="UTC")
    c = 1.1 + np.cumsum(np.random.default_rng(0).normal(0, 1e-4, n))
    df = pd.DataFrame({"open": c, "high": c + 2e-4, "low": c - 2e-4, "close": c + 1e-5, "volume": 1.0}, index=idx)
    monkeypatch.setattr(store, "M15", tmp_path)
    tmp_path.mkdir(exist_ok=True)
    df.to_parquet(tmp_path / "2026-01.parquet")
    main._cache.update(key=None, m15=None, tf={})
    return df


def test_candles_before_pagination_and_lines(tmp_path, monkeypatch):
    df = make(tmp_path, monkeypatch)
    cl = TestClient(main.app)
    a = cl.get("/api/candles", params={"tf": "15m", "limit": 100, "ema": "20", "sma": "50"}).json()
    assert len(a["candles"]) == 100 and a["more"] is True
    assert a["candles"][-1]["time"] == int(df.index[-1].timestamp())
    assert len(a["ema"]["20"]) == 100 and len(a["sma"]["50"]) == 100
    b = cl.get("/api/candles", params={"tf": "15m", "limit": 100, "before": a["candles"][0]["time"]}).json()
    assert b["candles"][-1]["time"] < a["candles"][0]["time"]
    assert b["candles"][-1]["time"] == a["candles"][0]["time"] - 900  # contiguous, no overlap or gap
    last = cl.get("/api/candles", params={"limit": 10, "before": int(df.index[5].timestamp())}).json()
    assert len(last["candles"]) == 5 and last["more"] is False


def test_daily_bars_start_at_17_new_york():
    # 20:00 UTC is 16:00 EDT (before the FX-day rollover); 22:00 UTC is 18:00 EDT (after it)
    idx = pd.to_datetime(["2026-10-01 20:00", "2026-10-01 22:00"], utc=True)
    df = pd.DataFrame({"open": [1.0, 2.0], "high": [1.0, 2.0], "low": [1.0, 2.0], "close": [1.0, 2.0], "volume": [1.0, 1.0]}, index=idx)
    d = main.fx_daily(df)
    assert list(d.index.tz_convert("America/New_York")) == [
        pd.Timestamp("2026-09-30 17:00", tz="America/New_York"),
        pd.Timestamp("2026-10-01 17:00", tz="America/New_York"),
    ]
    assert list(d["open"]) == [1.0, 2.0]


def test_validation(tmp_path, monkeypatch):
    make(tmp_path, monkeypatch)
    cl = TestClient(main.app)
    assert cl.get("/api/candles", params={"tf": "5m"}).status_code == 400
    assert cl.get("/api/candles", params={"ema": "0"}).status_code == 400
    assert cl.get("/api/meta").json()["bars"] == 3000
