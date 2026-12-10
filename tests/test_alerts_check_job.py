"""alerts_check (#147): threshold rules fire once per open event, on the latest close.

Needs PF_TEST_DATABASE_URL. Each test starts from a migrated, empty database.
"""

from __future__ import annotations

import datetime as dt
import os

import psycopg
import pytest

from app.worker import alerts_check
from tests.db_reset import reset_database

DB_URL = os.environ.get("PF_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DB_URL, reason="needs PF_TEST_DATABASE_URL")


@pytest.fixture
def conn(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", DB_URL)
    reset_database(DB_URL)
    c = psycopg.connect(DB_URL.replace("postgresql+psycopg://", "postgresql://"))
    yield c
    c.close()


def _seed(conn, close: str, condition: dict) -> int:
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO ref.instruments (kind, display_symbol, name, native_currency,"
            " source, retrieved_at)"
            " VALUES ('equity', 'ACME', 'Acme', 'USD', 'test', now()) RETURNING id"
        )
        iid = cur.fetchone()[0]
        cur.execute(
            "INSERT INTO market.prices_daily (instrument_id, trade_date, close, source,"
            " retrieved_at, currency)"
            " VALUES (%s, %s, %s, 'test', now(), 'USD')",
            (iid, dt.date(2026, 12, 9), close),
        )
        cur.execute(
            "INSERT INTO notify.rules (kind, target, condition, enabled)"
            " VALUES ('threshold', 'ACME', %s::jsonb, true) RETURNING id",
            (psycopg.types.json.Jsonb(condition),),
        )
        rule_id = cur.fetchone()[0]
    conn.commit()
    return rule_id


def _events(conn) -> int:
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM notify.events")
        return cur.fetchone()[0]


def test_fires_once_then_waits_for_ack(conn) -> None:
    _seed(conn, "150.00", {"above": "100"})
    assert alerts_check.run_threshold_rules(conn)["fired"] == 1
    assert _events(conn) == 1
    again = alerts_check.run_threshold_rules(conn)
    assert again["fired"] == 0 and again["open"] == 1
    assert _events(conn) == 1


def test_acknowledged_event_lets_the_rule_fire_again(conn) -> None:
    _seed(conn, "150.00", {"above": "100"})
    alerts_check.run_threshold_rules(conn)
    with conn.cursor() as cur:
        cur.execute("UPDATE notify.events SET acknowledged = true, acked_at = now()")
    conn.commit()
    assert alerts_check.run_threshold_rules(conn)["fired"] == 1
    assert _events(conn) == 2


def test_rule_that_does_not_hold_records_nothing(conn) -> None:
    _seed(conn, "90.00", {"above": "100"})
    counts = alerts_check.run_threshold_rules(conn)
    assert counts["fired"] == 0 and _events(conn) == 0


def test_no_stored_close_is_unavailable_not_fired(conn) -> None:
    rule_id = _seed(conn, "1.00", {"above": "100"})
    with conn.cursor() as cur:
        cur.execute("DELETE FROM market.prices_daily")
        cur.execute("UPDATE notify.rules SET target = 'NOPE' WHERE id = %s", (rule_id,))
    conn.commit()
    counts = alerts_check.run_threshold_rules(conn)
    assert counts["unavailable"] == 1 and _events(conn) == 0
