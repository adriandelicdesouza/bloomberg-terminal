"""Digest job (#150): builds from stored rows with a fake connection; no network."""

import datetime as dt
import socket
from zoneinfo import ZoneInfo

import pytest

from app.worker import digest as job

TZ = ZoneInfo("America/Toronto")
D = dt.date(2026, 12, 7)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("digest job made a network call")

    monkeypatch.setattr(socket, "create_connection", boom)
    monkeypatch.setattr(socket.socket, "connect", boom)


class FakeCursor:
    def __init__(self, conn):
        self.conn = conn
        self.rows = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=()):
        self.conn.log.append((sql, params))
        if "pf.nav_daily" in sql:
            self.rows = [self.conn.nav] if self.conn.nav else []
        elif "notify.events" in sql:
            self.rows = self.conn.events
        elif "source.filings" in sql:
            self.rows = self.conn.filings
        elif "notify.digests" in sql and "SELECT 1" in sql:
            self.rows = [(1,)] if self.conn.existing else []
        else:
            self.rows = []

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return list(self.rows)


class FakeConn:
    def __init__(self, nav=None, events=(), filings=(), existing=False):
        self.nav, self.events, self.filings, self.existing = (
            nav,
            events,
            filings,
            existing,
        )
        self.log, self.stored, self.commits = [], [], 0

    def cursor(self):
        return FakeCursor(self)

    def commit(self):
        self.commits += 1


def test_renders_and_stores_from_stored_rows(monkeypatch):
    conn = FakeConn(
        nav=(dt.date(2026, 12, 4), "1234567.5", "-250.1"),
        events=[("warning", {"text": "AAPL above 300"})],
        filings=[("10-Q", "0001-26-000001", "https://sec.example/q3", "SEC EDGAR")],
    )
    stored = []
    monkeypatch.setattr(
        job,
        "store_digest",
        lambda c, d, body, headlines=None: stored.append((d, body)) or 1,
    )
    counts = job.run_digest(conn, D)
    assert counts == {"stored": 1, "existing": 0}
    assert conn.commits == 1
    ((d, body),) = stored
    assert d == D
    assert "- NAV: 1,234,567.50 (as of 2026-12-04)" in body
    assert "- P&L: -250.10 USD" in body
    assert "- [warning] AAPL above 300" in body
    assert "- 10-Q 0001-26-000001 (SEC EDGAR) https://sec.example/q3" in body
    assert "- Headlines: unavailable (no verified headline source)" in body


def test_missing_nav_stays_unavailable(monkeypatch):
    conn = FakeConn()
    body_seen = {}
    monkeypatch.setattr(
        job,
        "store_digest",
        lambda c, d, body, headlines=None: body_seen.setdefault("b", body) and 1,
    )
    job.run_digest(conn, D)
    assert "- NAV: unavailable (no stored NAV for this date)" in body_seen["b"]
    assert "- P&L: unavailable (no stored P&L for this date)" in body_seen["b"]


def test_existing_row_is_a_noop(monkeypatch):
    conn = FakeConn(existing=True)
    called = []
    monkeypatch.setattr(job, "store_digest", lambda *a, **k: called.append(a) or 1)
    assert job.run_digest(conn, D) == {"stored": 0, "existing": 1}
    assert called == []


def test_job_uses_toronto_date_of_slot(monkeypatch):
    seen = []
    monkeypatch.setattr(
        job, "run_digest", lambda conn, d: seen.append(d) or {"stored": 1}
    )

    class Ctx:
        def __enter__(self):
            return object()

        def __exit__(self, *exc):
            return False

    fn = job.make_job(connect=lambda: Ctx())
    slot = dt.datetime(2026, 12, 7, 23, 0, tzinfo=TZ)
    fn({"slot": slot})
    assert seen == [D]


def test_job_overnight_tue_to_sat_stamps_prior_weekday(monkeypatch):
    seen = []
    monkeypatch.setattr(
        job, "run_digest", lambda conn, d: seen.append(d) or {"stored": 1}
    )

    class Ctx:
        def __enter__(self):
            return object()

        def __exit__(self, *exc):
            return False

    fn = job.make_job(connect=lambda: Ctx())
    # Tuesday 05:30 AM -> Monday 2026-12-07; Saturday 05:30 AM -> Friday 2026-12-11.
    fn({"slot": dt.datetime(2026, 12, 8, 5, 30, tzinfo=TZ)})
    fn({"slot": dt.datetime(2026, 12, 12, 5, 30, tzinfo=TZ)})
    assert seen == [dt.date(2026, 12, 7), dt.date(2026, 12, 11)]
