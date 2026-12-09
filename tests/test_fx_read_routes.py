"""FX research read routes (#217): ok, unavailable and empty, and read-only.

The forex routes need no database. The research store (Parquet, not in git)
is replaced by a synthetic 15m frame where the test needs bars; the EMA and
SMA are checked against a plain Python recurrence.
"""

from __future__ import annotations

import json
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.api.routers import forex


@pytest.fixture
def client():
    return TestClient(create_app(session_factory=None))


@pytest.fixture
def ledger_file(tmp_path, monkeypatch):
    path = tmp_path / "runs.jsonl"
    freeze = {
        "type": "freeze",
        "stage": "stage-x",
        "hash": "abcdef0123456789",
        "config": {"name": "stage-x"},
        "at": "2026-11-15T03:53:47+00:00",
    }
    score = {
        "type": "score",
        "stage": "stage-x",
        "hash": "abcdef0123456789",
        "run": 1,
        "result": {
            "run": 1,
            "test": ["2026-02-01 00:00:00", "2026-08-01 00:00:00"],
            "horizons": {
                "15m": {
                    "direction": {
                        "brier_model": 0.25,
                        "brier_base": 0.2500,
                        "logloss_model": 0.69,
                        "logloss_base": 0.6931,
                    }
                }
            },
        },
        "at": "2026-11-16T03:00:00+00:00",
    }
    path.write_text(json.dumps(freeze) + "\n" + json.dumps(score) + "\n")
    monkeypatch.setenv("FX_LEDGER_PATH", str(path))
    return path


def test_ledger_ok_shows_freeze_and_score_rows(client, ledger_file):
    body = client.get("/api/fx/ledger").json()
    assert body["status"] == "ok"
    assert body["as_of"] == "2026-11-16T03:00:00+00:00"
    frozen, scored = body["rows"]
    assert frozen["status"]["value"] == "frozen"
    assert frozen["logloss_vs_base"]["status"] == "unavailable"
    assert scored["run_id"]["value"] == "stage-x-1"
    assert scored["status"]["value"] == "scored"
    assert scored["test_block"]["value"] == "2026-02-01 00:00:00 to 2026-08-01 00:00:00"
    assert Decimal(scored["logloss_vs_base"]["value"]) == Decimal("0.69") - Decimal(
        "0.6931"
    )
    assert Decimal(scored["brier_vs_base"]["value"]) == Decimal("0.25") - Decimal(
        "0.2500"
    )


def test_ledger_unavailable_when_file_missing(client, tmp_path, monkeypatch):
    monkeypatch.setenv("FX_LEDGER_PATH", str(tmp_path / "absent.jsonl"))
    body = client.get("/api/fx/ledger").json()
    assert body["status"] == "unavailable"
    assert body["rows"] == []


def test_ledger_empty_file_is_ok_with_no_rows(client, tmp_path, monkeypatch):
    path = tmp_path / "empty.jsonl"
    path.write_text("")
    monkeypatch.setenv("FX_LEDGER_PATH", str(path))
    body = client.get("/api/fx/ledger").json()
    assert body["status"] == "ok"
    assert body["rows"] == []
    assert body["as_of"] is None


def test_ledger_file_is_not_changed_by_reads(client, ledger_file):
    before = ledger_file.read_bytes()
    client.get("/api/fx/ledger")
    client.get("/api/fx/status")
    client.get("/api/fx/candles")
    assert ledger_file.read_bytes() == before


def test_no_route_writes():
    # From the trusted LAN the write guard passes, so the router itself answers.
    lan = TestClient(create_app(session_factory=None), client=("192.168.2.40", 50000))
    for path in ("/api/fx/ledger", "/api/fx/status", "/api/fx/candles"):
        assert lan.post(path, json={}).status_code == 405


def test_status_unavailable_without_store(client, tmp_path, monkeypatch):
    monkeypatch.setenv("FX_DATA_DIR", str(tmp_path / "no-store"))
    body = client.get("/api/fx/status").json()
    for key in ("first_bar", "last_bar", "bars", "gaps_open", "source"):
        assert body[key]["status"] == "unavailable"
        assert body[key]["reason"]


def _synthetic_frame(n: int):
    import pandas as pd

    idx = pd.date_range("2026-01-05 00:00", periods=n, freq="15min")
    base = [1.10 + 0.0001 * ((i * 37) % 50) for i in range(n)]
    close = pd.Series(base, index=idx)
    return pd.DataFrame(
        {
            "open": close.shift(1).fillna(close.iloc[0]),
            "high": close + 0.0003,
            "low": close - 0.0003,
            "close": close,
            "volume": 1.0,
        },
        index=idx,
    )


def test_status_ok_from_store(client, monkeypatch):
    frame = _synthetic_frame(200)
    monkeypatch.setattr(forex, "_load_store", lambda: (frame, None))
    body = client.get("/api/fx/status").json()
    assert body["bars"]["status"] == "ok"
    assert body["bars"]["value"] == "200"
    assert body["first_bar"]["value"] == frame.index.min().isoformat()
    # Pull and gap accounting are not in the store: unavailable, not invented.
    assert body["last_pull"]["status"] == "unavailable"
    assert body["gaps_repaired"]["status"] == "unavailable"


def test_candles_unavailable_for_unknown_pair(client):
    body = client.get("/api/fx/candles", params={"pair": "GBPUSD"}).json()
    assert body["status"] == "unavailable"
    assert body["bars"] == []


def test_candles_unavailable_without_store(client, tmp_path, monkeypatch):
    monkeypatch.setenv("FX_DATA_DIR", str(tmp_path / "no-store"))
    body = client.get("/api/fx/candles").json()
    assert body["status"] == "unavailable"
    assert body["ema"] == [] and body["sma"] == []


def test_candles_ema_sma_match_plain_recurrence(client, monkeypatch):
    frame = _synthetic_frame(400)
    monkeypatch.setattr(forex, "_load_store", lambda: (frame, None))
    body = client.get(
        "/api/fx/candles",
        params={"pair": "EURUSD", "bars": "1H", "range": "ALL", "ema": 20, "sma": 50},
    ).json()
    assert body["status"] == "ok"
    # Recompute the 1H closes and the indicators independently.
    hourly = frame["close"].resample("1h", label="left", closed="left").last().dropna()
    series = [float(v) for v in hourly.tolist()]
    alpha = 2 / (20 + 1)
    ema_ref = [series[0]]
    for v in series[1:]:
        ema_ref.append(alpha * v + (1 - alpha) * ema_ref[-1])
    ema_out = {t: float(v) for t, v in body["ema"]}
    bar_times = [r[0] for r in body["bars"]]
    for t, ref in zip(bar_times, ema_ref[-len(bar_times) :], strict=True):
        if t in ema_out:
            assert ema_out[t] == pytest.approx(ref, rel=1e-9, abs=1e-12)
    sma_out = {t: float(v) for t, v in body["sma"]}
    for i, t in enumerate(bar_times):
        j = len(series) - len(bar_times) + i
        if j >= 49:
            assert sma_out[t] == pytest.approx(
                sum(series[j - 49 : j + 1]) / 50, rel=1e-9
            )
        else:
            assert t not in sma_out  # warm-up bars carry no SMA value


def test_candles_downsample_keeps_latest_bar(client, monkeypatch):
    frame = _synthetic_frame(4000)
    monkeypatch.setattr(forex, "_load_store", lambda: (frame, None))
    body = client.get(
        "/api/fx/candles",
        params={"pair": "EURUSD", "bars": "15m", "range": "ALL", "max_points": 50},
    ).json()
    assert body["status"] == "ok"
    assert len(body["bars"]) <= 50
    assert body["bars"][-1][0] == frame.index.max().isoformat()


def test_candles_rejects_bad_parameters(client):
    assert client.get("/api/fx/candles", params={"pair": "eur/usd"}).status_code == 422
    assert client.get("/api/fx/candles", params={"bars": "7m"}).status_code == 422
    assert client.get("/api/fx/candles", params={"max_points": 1}).status_code == 422


def test_openapi_lists_fx_routes():
    paths = set(create_app(session_factory=None).openapi()["paths"])
    for expected in ["/api/fx/candles", "/api/fx/ledger", "/api/fx/status"]:
        assert expected in paths
