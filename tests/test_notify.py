"""Notification framework (#146): outbound ships disabled and never sends."""

import os
import socket

import pytest

from app.notify.core import Event, outbound_enabled, record_event

DB_URL = os.environ.get("PF_TEST_DATABASE_URL")


class RecordingChannel:
    def __init__(self, name="email", fail=False):
        self.name, self.fail, self.sent = name, fail, []

    def send(self, subject, body):
        self.sent.append((subject, body))
        if self.fail:
            raise OSError("smtp down")


@pytest.mark.parametrize(
    "env,expected",
    [
        ({}, False),
        ({"NOTIFY_OUTBOUND_ENABLED": "0"}, False),
        ({"NOTIFY_OUTBOUND_ENABLED": "yes"}, False),
        ({"NOTIFY_OUTBOUND_ENABLED": "1"}, True),
    ],
)
def test_flag_defaults_off(env, expected):
    assert outbound_enabled(env) is expected


class FakeCursor:
    def __init__(self, log):
        self.log, self.n = log, 0

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params):
        self.log.append((sql.split()[2], params))

    def fetchone(self):
        self.n += 1
        return (self.n,)


class FakeConn:
    def __init__(self):
        self.log = []

    def cursor(self):
        return FakeCursor(self.log)


def test_flag_off_suppresses_and_makes_no_network_call(monkeypatch):
    def no_network(*a, **k):
        raise AssertionError("network call attempted with outbound disabled")

    monkeypatch.setattr(socket, "create_connection", no_network)
    monkeypatch.setattr(socket.socket, "connect", no_network)
    channels = [RecordingChannel("email"), RecordingChannel("push")]
    conn = FakeConn()
    counts = record_event(
        conn, Event(None, "warning", {"title": "AAPL near stop"}), channels, env={}
    )
    assert counts == {"suppressed": 2, "sent": 0, "failed": 0}
    assert all(c.sent == [] for c in channels)
    statuses = [p[2] for t, p in conn.log if t == "notify.outbound"]
    assert statuses == ["suppressed", "suppressed"]


def test_flag_on_sends_and_records_failures():
    ok, bad = RecordingChannel("email"), RecordingChannel("push", fail=True)
    conn = FakeConn()
    counts = record_event(
        conn,
        Event(1, "info", {"text": "hi"}),
        [ok, bad],
        env={"NOTIFY_OUTBOUND_ENABLED": "1"},
    )
    assert counts == {"suppressed": 0, "sent": 1, "failed": 1}
    assert ok.sent == [("info alert", "hi")]
    errors = [p[4] for t, p in conn.log if t == "notify.outbound"]
    assert errors == [None, "OSError: smtp down"]


def test_bad_severity_rejected():
    with pytest.raises(ValueError):
        record_event(FakeConn(), Event(None, "loud", {}))


@pytest.mark.skipif(not DB_URL, reason="set PF_TEST_DATABASE_URL (migrated to head)")
def test_rows_in_postgres():
    import psycopg

    from app.notify.core import create_rule

    conn = psycopg.connect(DB_URL.replace("postgresql+psycopg://", "postgresql://"))
    try:
        rule = create_rule(conn, "threshold", "AAPL", {"above": "300"})
        record_event(
            conn, Event(rule, "warning", {"title": "x"}), [RecordingChannel()], env={}
        )
        row = conn.execute(
            "SELECT o.status, o.attempted_at FROM notify.outbound o "
            "JOIN notify.events e ON e.id = o.event_id WHERE e.rule_id = %s",
            (rule,),
        ).fetchone()
        assert row == ("suppressed", None)
    finally:
        conn.rollback()
        conn.close()
