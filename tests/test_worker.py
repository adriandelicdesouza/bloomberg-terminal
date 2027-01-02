"""Worker, job runs and the procrastinate queue (#136).

Database tests run only when PF_TEST_DATABASE_URL names a disposable Postgres 17
database (they migrate it down and up). Pure tests always run.
"""

import datetime as dt
import os
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app.worker import jobs
from app.worker.config import load_schedule
from app.worker.jobs import (
    Job,
    TransientError,
    execute,
    last_slot,
    slot_key,
    slot_trading_date,
)

DB_URL = os.environ.get("PF_TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not DB_URL, reason="set PF_TEST_DATABASE_URL")
ROOT = Path(__file__).resolve().parents[1]
TZ = "America/Toronto"


def test_schedule_file_parses_and_names_known_jobs():
    s = load_schedule()
    assert s.timezone == TZ
    assert s.jobs["heartbeat"].cron == "*/15 * * * *"
    assert s.jobs["chain_snapshot"].cron == "0 4 * * 2-6"
    assert s.jobs["filings_check"].cron == "20 4 * * 2-6"
    assert s.jobs["revalue_rescore"].cron == "45 4 * * 2-6"
    assert s.jobs["digest"].cron == "30 5 * * 2-6"
    assert s.jobs["econ_refresh"].cron == "45 5 * * *"
    assert set(s.jobs) <= set(jobs.REGISTRY)


@pytest.mark.parametrize(
    ("slot", "expected"),
    [
        # Tue-Sat 04:00-06:00 AM Toronto -> prior weekday (Mon-Fri).
        (dt.datetime(2026, 12, 8, 4, 0, tzinfo=ZoneInfo(TZ)), dt.date(2026, 12, 7)),
        (dt.datetime(2026, 12, 9, 4, 20, tzinfo=ZoneInfo(TZ)), dt.date(2026, 12, 8)),
        (dt.datetime(2026, 12, 10, 4, 45, tzinfo=ZoneInfo(TZ)), dt.date(2026, 12, 9)),
        (dt.datetime(2026, 12, 11, 5, 30, tzinfo=ZoneInfo(TZ)), dt.date(2026, 12, 10)),
        (dt.datetime(2026, 12, 12, 5, 30, tzinfo=ZoneInfo(TZ)), dt.date(2026, 12, 11)),
        # Sun/Mon early morning -> Friday.
        (dt.datetime(2026, 12, 13, 4, 0, tzinfo=ZoneInfo(TZ)), dt.date(2026, 12, 11)),
        (dt.datetime(2026, 12, 14, 4, 0, tzinfo=ZoneInfo(TZ)), dt.date(2026, 12, 11)),
        # Afternoon/evening slots -> same calendar day.
        (dt.datetime(2026, 12, 7, 17, 45, tzinfo=ZoneInfo(TZ)), dt.date(2026, 12, 7)),
        (dt.datetime(2026, 12, 7, 23, 0, tzinfo=ZoneInfo(TZ)), dt.date(2026, 12, 7)),
        # UTC input converts to Toronto first (09:00Z == 04:00 EST on Tue -> Mon).
        (dt.datetime(2026, 12, 8, 9, 0, tzinfo=dt.UTC), dt.date(2026, 12, 7)),
        # Summer EDT (08:00Z == 04:00 EDT on Tue 2026-07-07 -> Mon 2026-07-06).
        (dt.datetime(2026, 7, 7, 8, 0, tzinfo=dt.UTC), dt.date(2026, 7, 6)),
    ],
)
def test_slot_trading_date_resolves_overnight_to_prior_weekday(slot, expected):
    assert slot_trading_date(slot) == expected


def test_last_slot_is_in_toronto_time_across_dst():
    # 17:30 Mon-Fri Toronto. 2026-11-02 is a Monday after the DST change (EST).
    now = dt.datetime(2026, 11, 2, 23, 0, tzinfo=dt.UTC)  # 18:00 EST
    slot = last_slot("30 17 * * 1-5", TZ, now)
    assert slot.isoformat() == "2026-11-02T17:30:00-05:00"
    summer = last_slot(
        "30 17 * * 1-5", TZ, dt.datetime(2026, 7, 6, 22, 0, tzinfo=dt.UTC)
    )
    assert summer.isoformat() == "2026-07-06T17:30:00-04:00"
    # Saturday: the latest slot is Friday's.
    sat = last_slot("30 17 * * 1-5", TZ, dt.datetime(2026, 11, 7, 15, 0, tzinfo=dt.UTC))
    assert sat.date() == dt.date(2026, 11, 6)


def test_slot_keys():
    slot = dt.datetime(2026, 12, 7, 17, 30, tzinfo=ZoneInfo(TZ))
    assert slot_key("prices", "day")(slot) == "prices:2026-12-07"
    assert slot_key("hb")(slot) == "hb:2026-12-07T17:30"


def test_build_app_registers_periodic_tasks_with_timezone():
    from procrastinate import testing

    from app.worker.queue import build_app, task_name

    app = build_app(load_schedule(), connector=testing.InMemoryConnector())
    assert task_name("heartbeat") in app.tasks
    periodic = list(app.periodic_registry.periodic_tasks.values())
    assert periodic[0].cron == "*/15 * * * *"
    assert str(periodic[0].tzinfo) == TZ


@pytest.fixture
def db(monkeypatch):
    import psycopg
    from alembic import command
    from alembic.config import Config

    monkeypatch.setenv("DATABASE_URL", DB_URL)
    # Drop every schema rather than downgrade: other test files leave rows behind
    # in the shared database, and a downgrade to base trips over their foreign keys.
    import sqlalchemy

    eng = sqlalchemy.create_engine(DB_URL)
    with eng.begin() as conn:
        names = (
            conn.execute(
                sqlalchemy.text(
                    "SELECT nspname FROM pg_namespace WHERE nspname NOT LIKE 'pg\\_%' "
                    "AND nspname <> 'information_schema'"
                )
            )
            .scalars()
            .all()
        )
        for name in names:
            conn.execute(sqlalchemy.text(f'DROP SCHEMA "{name}" CASCADE'))
        conn.execute(sqlalchemy.text("CREATE SCHEMA public"))
    eng.dispose()
    cfg = Config(str(ROOT / "app" / "migrations" / "alembic.ini"))
    command.upgrade(cfg, "head")
    conn = psycopg.connect(DB_URL.replace("postgresql+psycopg://", "postgresql://"))
    conn.execute(
        "INSERT INTO jobs.definitions (name, schedule) VALUES ('heartbeat', '*/15 * * "
        "* *'),"
        " ('flaky', '0 * * * *'), ('broken', '0 * * * *')"
    )
    conn.commit()
    yield conn
    conn.close()


def _runs(conn):
    return conn.execute(
        "SELECT definition, status, idempotency_key FROM jobs.runs ORDER BY id"
    ).fetchall()


@needs_db
def test_migration_round_trip_keeps_platform_job_tables(db):
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ROOT / "app" / "migrations" / "alembic.ini"))
    command.downgrade(cfg, "0004")
    names = {
        r[0]
        for r in db.execute("SELECT tablename FROM pg_tables WHERE schemaname='jobs'")
    }
    assert names == {"definitions", "runs", "data_quality"}
    command.upgrade(cfg, "head")
    names = {
        r[0]
        for r in db.execute("SELECT tablename FROM pg_tables WHERE schemaname='jobs'")
    }
    assert "procrastinate_jobs" in names


@needs_db
def test_rerun_with_same_key_is_a_noop(db):
    slot = dt.datetime(2026, 12, 7, 9, 15, tzinfo=ZoneInfo(TZ))
    hb = jobs.REGISTRY["heartbeat"]
    assert execute(db, hb, slot).status == "succeeded"
    assert execute(db, hb, slot).status == "skipped"
    assert _runs(db) == [("heartbeat", "succeeded", "heartbeat:2026-12-07T09:15")]
    row = db.execute("SELECT counts, finished_at IS NOT NULL FROM jobs.runs").fetchone()
    assert row == ({"beats": 1}, True)


@needs_db
def test_transient_failure_is_retried_on_the_same_row(db):
    calls = []

    def flaky(params):
        calls.append(1)
        if len(calls) == 1:
            raise TransientError("HTTP 503")
        return {"rows": 3}

    job = Job("flaky", flaky, slot_key("flaky", "hour"))
    slot = dt.datetime(2026, 12, 7, 9, tzinfo=ZoneInfo(TZ))
    with pytest.raises(TransientError):
        execute(db, job, slot)
    assert _runs(db)[0][1] == "failed"
    assert execute(db, job, slot).status == "succeeded"
    assert _runs(db) == [("flaky", "succeeded", "flaky:2026-12-07T09")]


@needs_db
def test_permanent_failure_is_recorded_not_raised(db):
    def broken(params):
        raise ValueError("bad_data: negative price")

    job = Job("broken", broken, slot_key("broken", "hour"))
    out = execute(db, job, dt.datetime(2026, 12, 7, 9, tzinfo=ZoneInfo(TZ)))
    assert out.status == "failed"
    err = db.execute("SELECT error FROM jobs.runs").fetchone()[0]
    assert err == "ValueError: bad_data: negative price"


@needs_db
def test_missed_daily_run_is_caught_up_once(db):
    hb = jobs.REGISTRY["heartbeat"]
    now = dt.datetime(2026, 12, 7, 15, 20, tzinfo=dt.UTC)  # 10:20 Toronto
    slot = jobs.missed_slot(db, hb, "*/15 * * * *", TZ, now)
    assert slot is not None and slot.strftime("%H:%M") == "10:15"
    execute(db, hb, slot)
    assert jobs.missed_slot(db, hb, "*/15 * * * *", TZ, now) is None


@needs_db
def test_scheduled_job_runs_through_the_queue_and_records_a_run(db, monkeypatch):
    import procrastinate

    from app.worker.config import conninfo
    from app.worker.queue import build_app, task_name

    monkeypatch.setenv("DATABASE_URL", DB_URL)
    queue_db = conninfo(search_path="jobs")
    app = build_app(
        load_schedule(), connector=procrastinate.SyncPsycopgConnector(conninfo=queue_db)
    )
    slot = dt.datetime(2026, 12, 7, 9, 30, tzinfo=ZoneInfo(TZ))
    with app.open():
        app.tasks[task_name("heartbeat")].defer(timestamp=int(slot.timestamp()))
    async_app = build_app(
        load_schedule(),
        connector=procrastinate.PsycopgConnector(conninfo=queue_db),
    )
    import asyncio

    async def work():
        async with async_app.open_async():
            await async_app.run_worker_async(
                queues=["jobs"], wait=False, install_signal_handlers=False
            )

    asyncio.run(work())
    assert _runs(db) == [("heartbeat", "succeeded", "heartbeat:2026-12-07T09:30")]


# --- Saved routines (M4, #721). Pure tests use a fake clock: `now` is passed in. ---

ROUTINE_TOML = """
timezone = "America/Toronto"

[jobs.heartbeat]
cron = "*/15 * * * *"
daily = false

[routines.evening]
cron = "30 17 * * 1-5"
description = "Test routine"
daily = true
steps = ["heartbeat", "heartbeat"]
"""


def _schedule(tmp_path, text):
    from app.worker.config import load_schedule as load

    path = tmp_path / "schedule.toml"
    path.write_text(text, encoding="utf-8")
    return load(path)


def test_routine_parses_into_schedule_and_job_table(tmp_path):
    s = _schedule(tmp_path, ROUTINE_TOML)
    assert s.routines["evening"].steps == ("heartbeat", "heartbeat")
    assert s.jobs["evening"].cron == "30 17 * * 1-5" and s.jobs["evening"].daily


@pytest.mark.parametrize(
    "body",
    [
        '[routines.r]\ncron = "0 * * * *"\nsteps = []\n',
        '[routines.r]\ncron = "0 * * * *"\nsteps = "heartbeat"\n',
        '[routines.r]\ncron = "0 * * * *"\nsteps = [1]\n',
    ],
)
def test_routine_steps_must_be_a_non_empty_list_of_names(tmp_path, body):
    with pytest.raises(ValueError, match="steps must be"):
        _schedule(tmp_path, body)


def test_routine_rejects_unknown_step_nested_routine_and_name_clash(tmp_path):
    from app.worker.routines import register_routines

    cases = {
        "unknown": '[routines.r]\ncron = "0 * * * *"\nsteps = ["no_such_job"]\n',
        "nested": (
            '[routines.a]\ncron = "0 * * * *"\nsteps = ["heartbeat"]\n'
            '[routines.b]\ncron = "0 * * * *"\nsteps = ["a"]\n'
        ),
        "clash": '[routines.heartbeat]\ncron = "0 * * * *"\nsteps = ["heartbeat"]\n',
    }
    for body in cases.values():
        with pytest.raises(ValueError):
            register_routines(_schedule(tmp_path, body))


def test_routine_is_registered_once_and_replaced_on_rebuild(tmp_path):
    from app.worker.routines import register_routines

    s = _schedule(tmp_path, ROUTINE_TOML)
    assert register_routines(s) == ["evening"]
    register_routines(s)  # rebuild must not raise a duplicate
    assert "evening" in jobs.REGISTRY
    assert "heartbeat" in jobs.REGISTRY and "heartbeat" not in s.routines
    jobs.REGISTRY.pop("evening")


def test_routine_appears_in_build_app_periodic_tasks(tmp_path):
    from procrastinate import testing

    from app.worker.queue import build_app, task_name

    s = _schedule(tmp_path, ROUTINE_TOML)
    app = build_app(s, connector=testing.InMemoryConnector())
    assert task_name("evening") in app.tasks
    crons = {
        p.periodic_id: p.cron for p in app.periodic_registry.periodic_tasks.values()
    }
    assert crons["evening"] == "30 17 * * 1-5"
    jobs.REGISTRY.pop("evening", None)


def test_routine_missed_slot_uses_fake_clock(tmp_path):
    from app.worker.routines import register_routines

    s = _schedule(tmp_path, ROUTINE_TOML)
    register_routines(s)
    routine = jobs.REGISTRY["evening"]
    # Thursday 2026-12-10 at 12:00 Toronto: the latest slot is Wednesday 17:30.
    now = dt.datetime(2026, 12, 10, 17, 0, tzinfo=ZoneInfo(TZ))
    slot = last_slot("30 17 * * 1-5", TZ, now)
    assert slot.isoformat() == "2026-12-09T17:30:00-05:00"
    assert routine.key(slot) == "evening:2026-12-09T17:30"
    jobs.REGISTRY.pop("evening", None)


@needs_db
def test_routine_runs_steps_in_order_and_records_each_run(db, monkeypatch, tmp_path):
    from app.worker.routines import register_routines

    monkeypatch.setenv("DATABASE_URL", DB_URL)
    s = _schedule(tmp_path, ROUTINE_TOML)
    register_routines(s)
    db.execute(
        "INSERT INTO jobs.definitions (name, schedule) "
        "VALUES ('evening', '30 17 * * 1-5')"
    )
    db.commit()
    slot = dt.datetime(2026, 12, 7, 17, 30, tzinfo=ZoneInfo(TZ))
    out = execute(db, jobs.REGISTRY["evening"], slot)
    assert out.status == "succeeded"
    rows = _runs(db)
    assert ("evening", "succeeded", "evening:2026-12-07T17:30") in rows
    assert ("heartbeat", "succeeded", "heartbeat:2026-12-07T17:30") in rows
    jobs.REGISTRY.pop("evening", None)


@needs_db
def test_routine_stops_at_first_failed_step(db, monkeypatch, tmp_path):
    from app.worker.routines import register_routines

    monkeypatch.setenv("DATABASE_URL", DB_URL)

    def bad(params):
        raise ValueError("bad_data: test")

    monkeypatch.setitem(
        jobs.REGISTRY, "bad_step", Job("bad_step", bad, slot_key("bad_step", "minute"))
    )
    body = '[routines.r2]\ncron = "0 * * * *"\nsteps = ["bad_step", "heartbeat"]\n'
    register_routines(_schedule(tmp_path, body))
    db.execute(
        "INSERT INTO jobs.definitions (name, schedule) VALUES ('r2', '0 * * * *')"
    )
    db.commit()
    slot = dt.datetime(2026, 12, 7, 9, 0, tzinfo=ZoneInfo(TZ))
    out = execute(db, jobs.REGISTRY["r2"], slot)
    assert out.status == "failed" and "bad_step" in out.error
    assert not any(r[0] == "heartbeat" for r in _runs(db))
    jobs.REGISTRY.pop("r2", None)


def test_worker_valuation_imports_without_api_web_deps():
    import subprocess
    import sys

    code = """
import sys
for mod in (
    "fastapi",
    "app.api.deps",
    "app.api.routers",
    "app.api.routers.sec",
):
    sys.modules[mod] = None
import app.api.db.sec_facts
import app.api.valuation.assumptions
import app.api.valuation.history
import app.api.valuation.service
import app.worker.rescore
import app.worker.revalue
"""
    res = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, res.stderr


def test_worker_dockerfile_copies_all_worker_app_api_imports():
    import ast
    import re

    dockerfile = (ROOT / "infra" / "worker.Dockerfile").read_text()
    copied: set[str] = set()
    for line in dockerfile.splitlines():
        m = re.match(r"^COPY\s+(\S+)\s+/srv/(\S+)", line.strip())
        if m:
            copied.add(m.group(1).rstrip("/"))

    def is_copied(rel: str) -> bool:
        p = Path(rel)
        return any(str(part) in copied for part in [p, *p.parents])

    scan_dirs = [ROOT / "app" / "worker", ROOT / "app" / "api" / "valuation"]
    missing: list[str] = []
    for folder in scan_dirs:
        for py in sorted(folder.glob("*.py")):
            tree = ast.parse(py.read_text())
            for node in ast.walk(tree):
                mods: list[str] = []
                if (
                    isinstance(node, ast.ImportFrom)
                    and node.module
                    and node.module.startswith("app.api")
                ):
                    mods.append(node.module)
                    if node.module == "app.api.valuation":
                        for alias in node.names:
                            mods.append(f"app.api.valuation.{alias.name}")
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name.startswith("app.api"):
                            mods.append(alias.name)
                for mod in mods:
                    rel_py = mod.replace(".", "/") + ".py"
                    rel_pkg = mod.replace(".", "/")
                    if not (is_copied(rel_py) or is_copied(rel_pkg)):
                        missing.append(f"{py.relative_to(ROOT)} -> {mod}")
    assert not missing, f"infra/worker.Dockerfile missing: {missing}"
