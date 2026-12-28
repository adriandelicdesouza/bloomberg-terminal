"""Route tests for saved peer sets, summary statistics and the bridge (#744).

No database: the session is a small fake and the peer lookup and DCF reference are
replaced. The write guard itself is covered by the app-wide auth tests.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from erp_engine.multiples import Fundamentals
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.deps import get_session
from app.api.routers import comps

PEER = Fundamentals(
    ticker="PEER",
    price=Decimal("20"),
    diluted_shares=Decimal("1000"),
    total_debt=Decimal("5000"),
    cash=Decimal("1000"),
    ltm_revenue=Decimal("12000"),
    ltm_ebitda=Decimal("2000"),
    ltm_eps=Decimal("1.6"),
    source="test fixture",
    as_of="2026-12-01",
)
DCF_OK = {
    "status": "ok",
    "fair_value": "10.0000",
    "p10": "7.0000",
    "p90": "14.0000",
    "source": "erp_engine",
    "as_of": "2026-12-01T00:00:00Z",
}


class FakeSession:
    def __init__(self, known):
        self.known = set(known)
        self.rows = {}
        self.committed = 0

    def get(self, model, key):
        if model is comps.Instrument:
            return object() if key in self.known else None
        return self.rows.get(key)

    def scalars(self, stmt):
        known = self.known

        class Result:
            def all(self):
                return sorted(known)

        return Result()

    def add(self, row):
        self.rows[row.instrument_id] = row

    def commit(self):
        self.committed += 1


def _app(session):
    app = FastAPI()
    app.dependency_overrides[get_session] = lambda: session
    app.include_router(comps.router)
    return TestClient(app)


@pytest.fixture
def session():
    return FakeSession({1, 2, 3})


@pytest.fixture
def client(session, monkeypatch):
    return _app(session)


def test_put_then_get_peers(client, session):
    r = client.put("/api/comps/1/peers", json={"peer_ids": [3, 2, 3, 1]})
    assert r.status_code == 200 and r.json()["peer_ids"] == [3, 2]
    assert session.committed == 1
    got = client.get("/api/comps/1/peers").json()
    assert got["peer_ids"] == [3, 2] and got["updated_at"]
    client.put("/api/comps/1/peers", json={"peer_ids": [2]})
    assert client.get("/api/comps/1/peers").json()["peer_ids"] == [2]


def test_get_peers_empty_when_unsaved(client):
    assert client.get("/api/comps/1/peers").json() == {
        "instrument_id": 1,
        "peer_ids": [],
        "updated_at": None,
    }


def test_put_unknown_peer_and_subject(client):
    r = client.put("/api/comps/1/peers", json={"peer_ids": [2, 99]})
    assert r.status_code == 422 and r.json()["detail"]["ids"] == [99]
    assert client.put("/api/comps/42/peers", json={"peer_ids": []}).status_code == 404
    assert client.get("/api/comps/42/peers").status_code == 404


def test_put_too_many_peers(client):
    r = client.put("/api/comps/1/peers", json={"peer_ids": list(range(2, 60))})
    assert r.status_code == 422


@pytest.fixture
def table_client(session, monkeypatch):
    monkeypatch.setattr(comps, "fundamentals_for", lambda s, i: PEER)
    monkeypatch.setattr(comps, "saved_peer_ids", lambda s, i: [2])
    monkeypatch.setattr(comps, "dcf_reference", lambda s, i: DCF_OK)
    return _app(session)


def test_saved_set_used_without_query_and_query_overrides(table_client):
    body = table_client.get("/api/comps/1").json()
    assert body["peer_source"] == "saved" and body["peer_ids"] == [2]
    assert body["peer_count"] == 1 and body["peers"]["2"]["ticker"] == "PEER"
    body = table_client.get("/api/comps/1", params={"peers": ""}).json()
    assert body["peer_source"] == "query" and body["peer_ids"] == []


def test_stats_include_quartiles_and_bridge_is_beside_dcf(table_client):
    body = table_client.get("/api/comps/1").json()
    ev = body["stats"]["EV/EBITDA"]
    assert ev["median"] == ev["p25"] == ev["p75"] == ev["mean"] == "12.00"
    assert body["bridge"]["dcf"] == DCF_OK
    implied = body["bridge"]["implied"]["EV/EBITDA"]
    assert implied["status"] == "ok" and implied["count"] == 1
    # subject matches peer inputs: 12x -> EV 24000, equity 20000, 20/share
    assert implied["median"] == "20.0000"
    assert implied["median_vs_dcf_pct"] == "100.00"


def test_unavailable_dcf_keeps_its_reason(session, monkeypatch):
    monkeypatch.setattr(comps, "fundamentals_for", lambda s, i: PEER)
    monkeypatch.setattr(comps, "saved_peer_ids", lambda s, i: [2])
    unavailable = {"status": "unavailable", "reason": "no SEC facts stored"}
    monkeypatch.setattr(comps, "dcf_reference", lambda s, i: unavailable)
    b = _app(session).get("/api/comps/1").json()["bridge"]
    assert b["dcf"] == unavailable
    assert "median_vs_dcf_pct" not in b["implied"]["P/E"]
