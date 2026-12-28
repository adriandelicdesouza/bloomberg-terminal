"""Route tests for comparable companies and precedent transactions (#719).

No database is needed: the peer lookup is replaced, and the precedent route takes
its deals from the request body.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from erp_engine.multiples import Fundamentals
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.deps import get_session
from app.api.routers import comps

PEER_OK = Fundamentals(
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


@pytest.fixture
def client(monkeypatch):
    def fake_lookup(session, instrument_id):
        if instrument_id == 2:
            return PEER_OK
        return Fundamentals(
            ticker=f"T{instrument_id}",
            price=None,
            diluted_shares=None,
            total_debt=None,
            cash=None,
            ltm_revenue=None,
            ltm_ebitda=None,
            ltm_eps=None,
            source=comps.NO_PROVIDER,
            as_of=None,
        )

    monkeypatch.setattr(comps, "fundamentals_for", fake_lookup)
    monkeypatch.setattr(
        comps,
        "dcf_reference",
        lambda session, iid: {"status": "unavailable", "reason": "test"},
    )
    app = FastAPI()
    app.dependency_overrides[get_session] = lambda: None
    app.include_router(comps.router)
    return TestClient(app)


def test_peer_table_hand_worked_and_unavailable(client):
    r = client.get("/api/comps/1", params={"peers": "2,3,2,1"})
    assert r.status_code == 200
    body = r.json()
    assert body["peer_count"] == 2
    peer = body["peers"]["2"]
    assert peer["status"] == "ok" and peer["as_of"] == "2026-12-01"
    assert peer["multiples"]["EV/EBITDA"] == {"status": "ok", "value": "12.00"}
    assert peer["multiples"]["P/E"] == {"status": "ok", "value": "12.50"}
    missing = body["peers"]["3"]
    assert missing["status"] == "unavailable"
    assert missing["source"] == comps.NO_PROVIDER
    assert missing["as_of"] is None
    assert missing["multiples"]["EV/Sales"]["status"] == "unavailable"
    assert "missing" in missing["multiples"]["EV/Sales"]["reason"]
    assert body["stats"]["EV/EBITDA"]["median"] == "12.00"
    assert body["stats"]["EV/EBITDA"]["count"] == 1


def test_bad_peer_id_is_422(client):
    assert client.get("/api/comps/1", params={"peers": "x"}).status_code == 422


def test_precedent_table(client):
    deal = {
        "target": "Target Co",
        "announced": "2026-06-01",
        "enterprise_value": "900",
        "ltm_revenue": "300",
        "ltm_ebitda": "90",
        "source": "manual: press release",
        "as_of": "2026-06-01",
    }
    no_ebitda = {**deal, "target": "B", "ltm_ebitda": None, "enterprise_value": "450"}
    r = client.post("/api/comps/precedents", json={"deals": [deal, no_ebitda]})
    assert r.status_code == 200
    rows = r.json()["deals"]
    assert rows[0]["multiples"]["EV/LTM revenue"]["value"] == "3.00"
    assert rows[0]["multiples"]["EV/LTM EBITDA"]["value"] == "10.00"
    assert rows[1]["multiples"]["EV/LTM EBITDA"]["status"] == "unavailable"
    stats = r.json()["stats"]["EV/LTM EBITDA"]
    assert stats["count"] == 1 and stats["median"] == "10.00"


def test_precedent_rejects_bad_numbers(client):
    deal = {
        "target": "C",
        "announced": "2026-06-01",
        "enterprise_value": "NaN",
        "source": "manual",
        "as_of": "2026-06-01",
    }
    r = client.post("/api/comps/precedents", json={"deals": [deal]})
    assert r.status_code == 422
