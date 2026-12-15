"""Route tests for OPAY (expiry payoff). No DB: the route is pure arithmetic."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routers.opay import router


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def _row(body: dict, price: str) -> dict:
    return next(r for r in body["value"]["rows"] if r["price"] == price)


def test_long_call_breakeven_and_dollars():
    # Long 1 call, strike 50, premium 0.70: breakeven 50.70 at expiry.
    r = _client().post(
        "/api/opay/payoff",
        json={
            "legs": [
                {
                    "kind": "call",
                    "side": 1,
                    "strike": "50",
                    "premium": "0.70",
                    "quantity": "1",
                }
            ],
            "points": 201,
        },
    )
    assert r.status_code == 200
    v = r.json()["value"]
    assert v["breakevens"] == ["50.70"]
    assert v["net_premium_usd"] == "70.00"
    assert v["multiplier"] == 100
    assert "convention" in v["multiplier_source"]
    # Price 60: intrinsic 10 per share = $1,000; profit $930.
    row = _row(r.json(), _nearest_price(v["rows"], 60.0))
    assert row["intrinsic_usd"] == f"{(float(row['price']) - 50) * 100:.2f}"
    assert float(row["profit_usd"]) == float(row["intrinsic_usd"]) - 70.0


def test_short_call_is_mirror_of_long():
    body = {
        "legs": [
            {
                "kind": "call",
                "side": -1,
                "strike": "50",
                "premium": "0.70",
                "quantity": "2",
            }
        ],
        "points": 101,
    }
    v = _client().post("/api/opay/payoff", json=body).json()["value"]
    assert v["net_premium_usd"] == "-140.00"
    assert v["breakevens"] == ["50.70"]
    for row in v["rows"]:
        assert float(row["profit_usd"]) == float(row["intrinsic_usd"]) + 140.0


def test_profit_at_spot_reported_only_when_spot_given():
    leg = [
        {"kind": "call", "side": 1, "strike": "50", "premium": "0.70", "quantity": "1"}
    ]
    no_spot = _client().post("/api/opay/payoff", json={"legs": leg}).json()["value"]
    assert "profit_at_spot_usd" not in no_spot
    with_spot = (
        _client()
        .post("/api/opay/payoff", json={"legs": leg, "spot": "42.93"})
        .json()["value"]
    )
    assert with_spot["profit_at_spot_usd"] == "-70.00"


def test_rejects_bad_legs():
    c = _client()
    assert c.post("/api/opay/payoff", json={"legs": []}).status_code == 422
    bad_side = [
        {"kind": "call", "side": 0, "strike": "50", "premium": "1", "quantity": "1"}
    ]
    assert c.post("/api/opay/payoff", json={"legs": bad_side}).status_code == 422
    five = [
        {
            "kind": "call",
            "side": 1,
            "strike": str(50 + i),
            "premium": "1",
            "quantity": "1",
        }
        for i in range(5)
    ]
    assert c.post("/api/opay/payoff", json={"legs": five}).status_code == 422


def test_rejects_non_numeric_and_out_of_range_values():
    c = _client()
    leg = {"kind": "call", "side": 1, "strike": "50", "premium": "1", "quantity": "1"}
    assert (
        c.post(
            "/api/opay/payoff", json={"legs": [{**leg, "strike": "abc"}]}
        ).status_code
        == 422
    )
    assert (
        c.post("/api/opay/payoff", json={"legs": [{**leg, "strike": "-5"}]}).status_code
        == 422
    )
    assert (
        c.post(
            "/api/opay/payoff", json={"legs": [{**leg, "quantity": "0"}]}
        ).status_code
        == 422
    )
    assert (
        c.post("/api/opay/payoff", json={"legs": [leg], "spot": "nan"}).status_code
        == 422
    )


def test_chart_points_match_rows_and_are_display_only():
    v = (
        _client()
        .post(
            "/api/opay/payoff",
            json={
                "legs": [
                    {
                        "kind": "call",
                        "side": 1,
                        "strike": "50",
                        "premium": "0.70",
                        "quantity": "1",
                    }
                ],
                "points": 11,
            },
        )
        .json()["value"]
    )
    assert len(v["chart_points"]) == len(v["rows"])
    assert v["chart_points"][0]["x"] == float(v["rows"][0]["price"])
    assert v["chart_points"][0]["y"] == float(v["rows"][0]["profit_usd"])


def _nearest_price(rows: list[dict], target: float) -> str:
    return min((r["price"] for r in rows), key=lambda p: abs(float(p) - target))
