"""Tests for GET /api/fx/diagnostics (#747). Read-only from stored records."""

from __future__ import annotations

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routers.forex import router


def _score(stage, run, horizons):
    return {
        "type": "score",
        "stage": stage,
        "run": run,
        "result": {"run": run, "horizons": horizons},
        "at": f"2026-11-{run:02d}T00:00:00+00:00",
    }


REL = [
    {"bin": 4, "n": 30, "mean_p": 0.45, "freq": 0.5},
    {"bin": 5, "n": 70, "mean_p": 0.55, "freq": 0.5},
]


@pytest.fixture
def client(monkeypatch, tmp_path):
    recs = [
        {
            "type": "freeze",
            "stage": "wf",
            "hash": "h",
            "at": "2026-11-01T00:00:00+00:00",
        }
    ]
    for run in range(1, 21):
        recs.append(
            _score(
                "wf",
                run,
                {
                    "15m": {
                        "beats_both_baselines": run <= 15,
                        "ece": 0.02,
                        "reliability": REL,
                    },
                    "1h": {"skipped": "too few rows"},
                },
            )
        )
    recs.append(
        _score("fvg", 2, {"15m": {"beats_both_baselines": True, "direction": {}}})
    )
    p = tmp_path / "runs.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in recs) + "\n")
    before = p.read_bytes()
    monkeypatch.setenv("FX_LEDGER_PATH", str(p))
    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)
    yield c
    assert p.read_bytes() == before  # never writes


def _h(body, stage, h):
    st = next(s for s in body["stages"] if s["stage"] == stage)
    return next(x for x in st["horizons"] if x["horizon"] == h)


def test_pass_counts_exclude_warmup_run(client):
    body = client.get("/api/fx/diagnostics").json()
    assert body["bar"] == {"beats": 14, "of": 20}
    h = _h(body, "wf", "15m")
    assert (h["beats"], h["scored"], h["bar"]) == (14, 19, 14)  # runs 2..15 beat
    assert h["passes_bar"] is True


def test_ece_and_reliability_are_stored_values(client):
    h = _h(client.get("/api/fx/diagnostics").json(), "wf", "15m")
    assert h["ece"] == "0.02"
    assert h["reliability"] == [
        {"mean_p": "0.45", "freq": "0.5", "n": 30},
        {"mean_p": "0.55", "freq": "0.5", "n": 70},
    ]


def test_missing_data_is_labelled_not_invented(client):
    body = client.get("/api/fx/diagnostics").json()
    h = _h(body, "wf", "15m")
    assert h["regimes"] is None and "regime" in h["missing"]["regimes"]
    skipped = _h(body, "wf", "1h")
    assert (
        skipped["ece"] is None
        and skipped["missing"]["reliability"] == "horizon not scored"
    )
    f = _h(body, "fvg", "15m")
    assert f["reliability"] == [] and f["missing"]["ece"]


def test_missing_ledger_is_unavailable(client, monkeypatch, tmp_path):
    monkeypatch.setenv("FX_LEDGER_PATH", str(tmp_path / "none.jsonl"))
    body = client.get("/api/fx/diagnostics").json()
    assert body["status"] == "unavailable" and body["stages"] == []


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_diagnostics_has_no_write_route(client, method):
    assert getattr(client, method)("/api/fx/diagnostics").status_code == 405
