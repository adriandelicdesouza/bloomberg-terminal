"""GET /api/jobs: worker status from the heartbeat run, and the row fields (#137).

Needs PF_TEST_DATABASE_URL. The module fixture resets the schema.
"""

from __future__ import annotations

import datetime as dt
import itertools

import pytest

from app.api.db.models_ops import JobDefinition, JobRun
from tests.api.conftest import DB_URL

pytestmark = pytest.mark.skipif(not DB_URL, reason="needs PF_TEST_DATABASE_URL")

_keys = itertools.count()


def _definition(s, name: str = "heartbeat", schedule: str = "*/15 * * * *") -> None:
    s.add(JobDefinition(name=name, schedule=schedule, enabled=True))
    s.flush()


def _run(
    s, definition: str, status: str, started: dt.datetime, error: str | None = None
) -> None:
    s.add(
        JobRun(
            definition=definition,
            started_at=started,
            finished_at=started,
            status=status,
            error=error,
            idempotency_key=f"test-{next(_keys)}",
        )
    )
    s.flush()


def _clear(session_factory) -> None:
    from sqlalchemy import text

    with session_factory() as s:
        s.execute(text("DELETE FROM jobs.runs"))
        s.execute(text("DELETE FROM jobs.definitions"))
        s.commit()


def test_worker_unavailable_without_a_heartbeat_run(client, session_factory) -> None:
    _clear(session_factory)
    with session_factory() as s:
        _definition(s)
        s.commit()
    body = client.get("/api/jobs").json()
    assert body["worker"]["status"] is None
    assert (
        body["worker"]["reason"] == "no heartbeat recorded; worker status unavailable"
    )


def test_worker_ok_from_a_recent_successful_heartbeat(client, session_factory) -> None:
    _clear(session_factory)
    now = dt.datetime.now(dt.UTC)
    with session_factory() as s:
        _definition(s)
        _run(s, "heartbeat", "succeeded", now - dt.timedelta(minutes=5))
        s.commit()
    body = client.get("/api/jobs").json()
    assert body["worker"]["status"] == "ok"
    assert body["worker"]["reason"] is None
    assert body["worker"]["since"] is not None


def test_worker_stale_when_the_last_heartbeat_is_old(client, session_factory) -> None:
    _clear(session_factory)
    now = dt.datetime.now(dt.UTC)
    with session_factory() as s:
        _definition(s)
        _run(s, "heartbeat", "succeeded", now - dt.timedelta(hours=3))
        s.commit()
    body = client.get("/api/jobs").json()
    assert body["worker"]["status"] == "stale"
    assert "min ago" in body["worker"]["reason"]


def test_worker_failing_when_the_last_heartbeat_failed(client, session_factory) -> None:
    _clear(session_factory)
    now = dt.datetime.now(dt.UTC)
    with session_factory() as s:
        _definition(s)
        _run(s, "heartbeat", "failed", now, error="boom")
        s.commit()
    body = client.get("/api/jobs").json()
    assert body["worker"]["status"] == "failing"


def test_rows_show_last_run_and_result(client, session_factory) -> None:
    _clear(session_factory)
    now = dt.datetime.now(dt.UTC)
    with session_factory() as s:
        _definition(s, name="prices_fx_daily", schedule="30 17 * * 1-5")
        _definition(s, name="filings_check", schedule="0 19 * * 1-5")
        _run(s, "prices_fx_daily", "succeeded", now)
        _run(s, "filings_check", "failed", now, error="SEC down")
        s.commit()
    rows = {r["name"]: r for r in client.get("/api/jobs").json()["rows"]}
    assert rows["prices_fx_daily"]["last_result"] == "OK"
    assert rows["filings_check"]["last_result"] == "FAILED: SEC down"
    assert rows["prices_fx_daily"]["schedule"] == "30 17 * * 1-5"


def test_next_run_is_the_next_slot_in_the_schedule_zone(
    client, session_factory
) -> None:
    _clear(session_factory)
    with session_factory() as s:
        _definition(s, name="heartbeat", schedule="*/15 * * * *")
        _definition(s, name="broken", schedule="not a cron")
        s.commit()
    rows = {r["name"]: r for r in client.get("/api/jobs").json()["rows"]}
    nxt = dt.datetime.fromisoformat(rows["heartbeat"]["next_run_at"])
    assert nxt > dt.datetime.now(dt.UTC)
    assert nxt.minute % 15 == 0 and nxt.second == 0
    assert rows["broken"]["next_run_at"] is None
