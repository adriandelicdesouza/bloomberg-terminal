"""ALRT routes (#151): events, ack, rules. DB tests run only with PF_TEST_DATABASE_URL
(a disposable Postgres 17; the module drops and recreates its schemas)."""

from __future__ import annotations

import datetime as dt
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app

DB_URL = os.environ.get("PF_TEST_DATABASE_URL")
ROOT = Path(__file__).resolve().parents[1]
LAN = ("192.168.2.40", 50000)
TOKEN = "test-token-0123456789"
AUTH = {"x-terminal-token": TOKEN}

pytestmark = pytest.mark.skipif(
    not DB_URL, reason="set PF_TEST_DATABASE_URL to a disposable Postgres 17 database"
)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("TERMINAL_API_TOKEN", TOKEN)
    monkeypatch.delenv("TERMINAL_TRUST_CF_ACCESS", raising=False)
    monkeypatch.delenv("TERMINAL_TRUST_LAN", raising=False)
    monkeypatch.delenv("NOTIFY_OUTBOUND_ENABLED", raising=False)


@pytest.fixture(scope="module")
def factory():
    if not DB_URL:
        pytest.skip("no database")
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker

    eng = create_engine(DB_URL)
    with eng.begin() as conn:
        names = (
            conn.execute(
                text(
                    "SELECT nspname FROM pg_namespace WHERE nspname NOT LIKE 'pg\\_%' "
                    "AND nspname <> 'information_schema'"
                )
            )
            .scalars()
            .all()
        )
        for name in names:
            conn.execute(text(f'DROP SCHEMA "{name}" CASCADE'))
        conn.execute(text("CREATE SCHEMA public"))
    eng.dispose()
    os.environ["DATABASE_URL"] = DB_URL.replace(
        "postgresql://", "postgresql+psycopg://"
    )
    command.upgrade(Config(str(ROOT / "app" / "migrations" / "alembic.ini")), "head")
    eng = create_engine(DB_URL)
    yield sessionmaker(bind=eng, expire_on_commit=False)
    eng.dispose()


def _client(factory) -> TestClient:
    return TestClient(create_app(session_factory=factory), client=LAN)


def _seed_event(factory, rule_id, acked=False):
    from app.api.db.models_ops import Event

    with factory() as s:
        e = Event(
            rule_id=rule_id,
            payload={
                "kind": "threshold",
                "display_name": "AAPL",
                "message": "AAPL above 300",
            },
            severity="warning",
            acknowledged=acked,
            acked_at=dt.datetime(2026, 12, 6, tzinfo=dt.UTC) if acked else None,
        )
        s.add(e)
        s.commit()
        return e.id


def test_events_listed_as_paused_while_outbound_off(factory):
    _seed_event(factory, None)
    body = _client(factory).get("/api/alerts/events").json()
    assert body["outbound_enabled"] is False
    row = body["rows"][0]
    assert row["delivered"] == "paused"
    assert row["display_name"] == "AAPL"
    assert row["message"] == "AAPL above 300"
    assert row["acked_at"] is None


def test_ack_sets_acked_at_and_filter_hides_it(factory):
    eid = _seed_event(factory, None)
    client = _client(factory)
    r = client.post(f"/api/alerts/events/{eid}/ack", headers=AUTH)
    assert r.status_code == 200 and r.json()["event"]["acked_at"] is not None
    unacked = client.get("/api/alerts/events", params={"ack": "false"}).json()["rows"]
    assert all(row["id"] != eid for row in unacked)


def test_ack_missing_event_is_404(factory):
    r = _client(factory).post("/api/alerts/events/999999999/ack", headers=AUTH)
    assert r.status_code == 404


def test_create_list_and_delete_rule(factory):
    client = _client(factory)
    r = client.post(
        "/api/alerts/rules",
        json={"instrument": "aapl", "condition": "above", "threshold": "300.50"},
        headers=AUTH,
    )
    assert r.status_code == 201
    rule = r.json()["rule"]
    assert rule["instrument"] == "AAPL"
    assert rule["condition_label"] == "price above"
    assert rule["threshold"] == "300.50"
    assert rule["status"] == "active"
    listed = client.get("/api/alerts/rules").json()["rows"]
    assert any(x["id"] == rule["id"] for x in listed)

    # An event linked to the rule keeps its history after the rule is deleted
    eid = _seed_event(factory, rule["id"])
    d = client.delete(f"/api/alerts/rules/{rule['id']}", headers=AUTH)
    assert d.status_code == 200
    assert (
        client.delete(f"/api/alerts/rules/{rule['id']}", headers=AUTH).status_code
        == 404
    )
    from app.api.db.models_ops import Event

    with factory() as s:
        assert s.get(Event, eid).rule_id is None


@pytest.mark.parametrize(
    "body",
    [
        {"instrument": "AAPL", "condition": "sideways", "threshold": "1"},
        {"instrument": "AAPL", "condition": "above", "threshold": "abc"},
        {"instrument": "AAPL", "condition": "above", "threshold": "-5"},
        {"instrument": "AAPL", "condition": "above", "threshold": "NaN"},
    ],
)
def test_bad_rule_rejected(factory, body):
    assert (
        _client(factory).post("/api/alerts/rules", json=body, headers=AUTH).status_code
        == 422
    )


def test_write_without_token_refused_from_outside_lan(factory):
    # the LAN client is trusted by app.api.auth; a public client without a token is
    # refused
    outside = TestClient(
        create_app(session_factory=factory), client=("203.0.113.9", 50000)
    )
    r = outside.post(
        "/api/alerts/rules",
        json={"instrument": "AAPL", "condition": "above", "threshold": "1"},
    )
    assert r.status_code == 401
