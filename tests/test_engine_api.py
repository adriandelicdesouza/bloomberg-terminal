import sys
import time
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
import engine_api  # noqa: E402


def test_clean_makes_json_safe():
    out = engine_api._clean(
        {
            "a": np.float64("nan"),
            "b": [np.inf, 1.5, np.int64(3)],
            "c": np.array([1.0, np.nan]),
        }
    )
    assert out == {"a": None, "b": [None, 1.5, 3.0], "c": [1.0, None]}


def test_polytope_mesh_of_a_cube():
    pts = np.array(
        [[x, y, z] for x in (0, 1) for y in (0, 1) for z in (0, 1)], dtype=float
    )
    mesh = engine_api._polytope_mesh(pts)
    assert (
        len(mesh["x"]) == 8
        and len(mesh["i"]) == 12
        and abs(mesh["volume"] - 1.0) < 1e-9
    )


def test_assumptions_validation():
    with pytest.raises(Exception):  # noqa: B017 - validation error type is pydantic internal
        engine_api.Assumptions(ticker="X", draws=10)
    with pytest.raises(Exception):  # noqa: B017 - validation error type is pydantic internal
        engine_api.Assumptions(ticker="X", correlation="bogus")
    assert engine_api.Assumptions(ticker="x").years == 10


def _wait(client, job):
    for _ in range(80):
        body = client.get(f"/api/engine/jobs/{job}").json()
        if body["status"] != "running":
            return body
        time.sleep(0.05)
    return body


def test_job_lifecycle_and_errors(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(engine_api.router)
    client = TestClient(app)

    def fake(p, progress):
        progress("working")
        if p.ticker.upper() == "BAD":
            raise ValueError("no such company")
        return {"ticker": p.ticker, "ok": True}

    monkeypatch.setattr(engine_api, "run_engine", fake)
    engine_api._jobs.clear()
    body = _wait(
        client, client.post("/api/engine/jobs", json={"ticker": "ok"}).json()["job"]
    )
    assert body["status"] == "done" and body["result"] == {"ticker": "ok", "ok": True}
    body = _wait(
        client, client.post("/api/engine/jobs", json={"ticker": "bad"}).json()["job"]
    )
    assert body["status"] == "error" and "no such company" in body["error"]
    assert client.get("/api/engine/jobs/nope").status_code == 404


def test_engine_audit_matches_research_engine_on_synthetic_facts(tmp_path):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from nd_geometry.company import analyse_company
    from synthetic_facts import make_raw

    a = analyse_company(
        "SYN",
        raw=make_raw(),
        market_price=40.0,
        draws=800,
        backtest=False,
        years=5,
        wacc_build=True,
        per_year=True,
        cache_dir=str(tmp_path),
        input_overrides={"rf": (0.03, 0.04, 0.05)},
    )
    audit = engine_api._audit(a)
    assert audit["erp_engine"].get("price") is not None, audit["erp_engine"]
    assert audit["erp_engine"]["output_hash"]
    rows = {r["row"]: r for r in audit["rows"]}
    assert list(rows) == ["engine", "oracle", "belief_median", "prior_run"]
    assert rows["engine"]["status"] == "baseline"
    assert rows["oracle"]["status"] in ("pass", "flag"), rows["oracle"]
    assert rows["belief_median"]["value"] is not None
    assert rows["prior_run"]["status"] == "unavailable"
    poly = engine_api._polytope(a)
    assert poly["vertices"] >= 4 and len(poly["mesh"]["i"]) >= 4
