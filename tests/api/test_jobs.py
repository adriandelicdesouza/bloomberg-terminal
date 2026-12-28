"""POST /api/jobs/{name}/trigger and GET /api/jobs/dq/{flag} (#746).

Needs PF_TEST_DATABASE_URL. Queue deferral is faked; no worker or procrastinate
connection is used.
"""

from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.api.db.models_ops import DataQuality, JobDefinition, JobRun
from app.api.main import create_app
from app.api.routers import jobs as jobs_router
from tests.api.conftest import DB_URL, add_stock

pytestmark = pytest.mark.skipif(not DB_URL, reason="needs PF_TEST_DATABASE_URL")


class FakeTask:
    def __init__(self, sink):
        self.sink = sink

    def defer(self, **kw):
        self.sink.append(kw["timestamp"])


class FakeApp:
    sink: list = []

    def open(self):
        import contextlib

        return contextlib.nullcontext()

    def configure_task(self, name, queue):
        self.names = (name, queue)
        return FakeTask(self.sink)


@pytest.fixture
def fake_queue(monkeypatch):
    FakeApp.sink = []
    monkeypatch.setattr(jobs_router, "get_queue_app", lambda: FakeApp())
    return FakeApp.sink


@pytest.fixture
def seeded(session_factory):
    with session_factory() as s:
        s.execute(text("DELETE FROM jobs.data_quality"))
        s.execute(text("DELETE FROM jobs.runs"))
        s.execute(text("DELETE FROM jobs.definitions"))
        s.add(JobDefinition(name="heartbeat", schedule="0 9 * * *", enabled=True))
        s.flush()
        s.commit()


def test_trigger_single_slot(client, seeded, fake_queue) -> None:
    r = client.post(
        "/api/jobs/heartbeat/trigger", json={"slot": "2026-12-01T09:00:00-05:00"}
    )
    assert r.status_code == 200
    assert r.json()["enqueued"] == 1
    assert len(fake_queue) == 1


def test_trigger_window_enumerates_cron_slots(client, seeded, fake_queue) -> None:
    r = client.post(
        "/api/jobs/heartbeat/trigger",
        json={"from": "2026-12-01T00:00:00-05:00", "to": "2026-12-05T23:00:00-05:00"},
    )
    assert r.status_code == 200
    assert r.json()["enqueued"] == 5
    assert len(set(fake_queue)) == 5  # distinct slots, so distinct idempotency keys


def test_trigger_rejects_window_over_31_days(client, seeded, fake_queue) -> None:
    r = client.post(
        "/api/jobs/heartbeat/trigger",
        json={"from": "2026-12-01T00:00:00-05:00", "to": "2027-01-05T00:00:00-05:00"},
    )
    assert r.status_code == 422
    assert fake_queue == []


def test_trigger_rejects_missing_or_mixed_args(client, seeded, fake_queue) -> None:
    assert client.post("/api/jobs/heartbeat/trigger", json={}).status_code == 422
    both = {
        "slot": "2026-12-01T09:00:00-05:00",
        "from": "2026-12-01T00:00:00-05:00",
        "to": "2026-12-02T00:00:00-05:00",
    }
    assert client.post("/api/jobs/heartbeat/trigger", json=both).status_code == 422


def test_trigger_unknown_job_is_404(client, seeded, fake_queue) -> None:
    r = client.post("/api/jobs/nope/trigger", json={"slot": "2026-12-01T09:00:00"})
    assert r.status_code == 404


def test_trigger_needs_write_auth(session_factory, seeded, fake_queue) -> None:
    outside = TestClient(
        create_app(session_factory=session_factory), client=("203.0.113.9", 5000)
    )
    r = outside.post("/api/jobs/heartbeat/trigger", json={"slot": "2026-12-01T09:00"})
    assert r.status_code == 401
    assert fake_queue == []


def test_dq_items_drilldown(client, session_factory, seeded) -> None:
    now = dt.datetime.now(dt.UTC)
    with session_factory() as s:
        inst = add_stock(s, "ZZDQ")
        s.add(
            JobRun(
                definition="heartbeat",
                started_at=now,
                finished_at=now,
                status="succeeded",
                idempotency_key="dq-ok",
            )
        )
        s.flush()
        run = s.query(JobRun).filter_by(idempotency_key="dq-ok").one()
        s.add(
            DataQuality(
                run_id=run.id, instrument_id=inst.id, flag="stale_price", detail="3d"
            )
        )
        s.commit()
    r = client.get("/api/jobs/dq/stale_price")
    assert r.status_code == 200
    row = r.json()["rows"][0]
    assert row["symbol"] == "ZZDQ"
    assert row["reason"] == "3d"
    assert row["last_success_at"] is not None
    assert row["link"] == "ZZDQ DES"


def test_dq_items_unknown_flag_is_404(client, seeded) -> None:
    assert client.get("/api/jobs/dq/no_such_flag").status_code == 404
