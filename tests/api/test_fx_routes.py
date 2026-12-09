"""Route tests for the FX read API (#217). Uses the committed fixture month
legacy/forex-research/data/m15/2024-03.parquet (synthetic, deterministic).

No DB is needed: the FX routes read files only.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routers.forex import router

ROOT = Path(__file__).resolve().parents[2]
FIXTURE_DIR = ROOT / "legacy" / "forex-research" / "data" / "m15"
LEDGER = ROOT / "packages" / "forex" / "ledger" / "runs.jsonl"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("FX_DATA_DIR", str(FIXTURE_DIR))
    monkeypatch.delenv("FX_LEDGER_PATH", raising=False)
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


@pytest.fixture
def m15() -> pd.DataFrame:
    return pd.read_parquet(FIXTURE_DIR / "2024-03.parquet")


def _reference(m15: pd.DataFrame, rule: str, ema_n: int, sma_n: int):
    """Mirrors packages/forex/src/forex/research/features.py (ewm span, adjust=False;
    rolling mean) applied to the same resampled bars the route uses."""
    agg = {"open": "first", "high": "max", "low": "min", "close": "last"}
    res = m15[list(agg)].resample(rule, label="left", closed="left").agg(agg)
    res = res.dropna(subset=["open"])
    close = res["close"]
    ema = close.ewm(span=ema_n, adjust=False).mean()
    sma = close.rolling(sma_n).mean()
    return res, ema, sma


def test_candles_ema_sma_match_reference(client, m15):
    r = client.get(
        "/api/fx/candles",
        params={
            "pair": "EURUSD",
            "bars": "1H",
            "range": "ALL",
            "ema": 20,
            "sma": 50,
            "max_points": 10000,
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    res, ema, sma = _reference(m15, "1h", 20, 50)
    assert len(body["bars"]) == len(res)
    assert body["bars"][0][0] == res.index[0].isoformat()
    assert body["as_of"] == res.index[-1].isoformat()

    got_ema = {t: float(v) for t, v in body["ema"]}
    for ts, v in ema.items():
        if pd.isna(v):
            continue
        assert got_ema[ts.isoformat()] == pytest.approx(v, rel=0, abs=1e-12)

    got_sma = {t: float(v) for t, v in body["sma"]}
    for ts, v in sma.items():
        if pd.isna(v):
            assert ts.isoformat() not in got_sma
            continue
        assert got_sma[ts.isoformat()] == pytest.approx(v, rel=0, abs=1e-12)


def test_candles_downsample_keeps_latest_bar(client, m15):
    r = client.get(
        "/api/fx/candles",
        params={"bars": "15m", "range": "ALL", "max_points": 100},
    )
    body = r.json()
    assert r.status_code == 200 and body["status"] == "ok"
    assert len(body["bars"]) <= 100
    assert body["bars"][-1][0] == m15.index[-1].isoformat()


def test_candles_unknown_pair_is_unavailable(client):
    body = client.get("/api/fx/candles", params={"pair": "GBPUSD"}).json()
    assert body["status"] == "unavailable"
    assert body["bars"] == [] and body["ema"] == [] and body["sma"] == []


def test_candles_missing_store_is_unavailable(client, monkeypatch, tmp_path):
    monkeypatch.setenv("FX_DATA_DIR", str(tmp_path))
    body = client.get("/api/fx/candles").json()
    assert body["status"] == "unavailable"
    assert body["reason"]


def test_status_reports_fixture_coverage(client, m15):
    body = client.get("/api/fx/status").json()
    assert body["first_bar"]["status"] == "ok"
    assert body["first_bar"]["value"] == m15.index.min().isoformat()
    assert body["last_bar"]["value"] == m15.index.max().isoformat()
    assert body["bars"]["value"] == str(len(m15))


def test_ledger_reads_committed_file(client):
    body = client.get("/api/fx/ledger").json()
    assert body["status"] == "ok"
    lines = [ln for ln in LEDGER.read_text().splitlines() if ln.strip()]
    assert body["as_of"] is not None
    assert len(body["rows"]) > 0
    assert len(body["rows"]) <= len(lines)


def test_ledger_missing_file_is_unavailable(client, monkeypatch, tmp_path):
    monkeypatch.setenv("FX_LEDGER_PATH", str(tmp_path / "absent.jsonl"))
    body = client.get("/api/fx/ledger").json()
    assert body["status"] == "unavailable"
    assert body["rows"] == []


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
@pytest.mark.parametrize(
    "path", ["/api/fx/candles", "/api/fx/ledger", "/api/fx/status"]
)
def test_no_route_writes(client, method, path):
    r = getattr(client, method)(path)
    assert r.status_code == 405
