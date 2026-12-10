"""Economic series refresh job (#143, series part). Fake facade, real Postgres when
set."""

import datetime as dt
import os
from decimal import Decimal
from zoneinfo import ZoneInfo

import psycopg
import pytest
from platform_data.provider import ErrorKind, Observation, ProviderError
from platform_data.result import Err, Ok

from app.worker import econ
from app.worker.jobs import REGISTRY, TransientError

DB_URL = os.environ.get("PF_TEST_DATABASE_URL")


@pytest.fixture(autouse=True)
def _clean_database(monkeypatch):
    """Start every test from a migrated, empty database (see tests/db_reset.py)."""
    if not DB_URL:
        return
    from tests.db_reset import reset_database

    monkeypatch.setenv("DATABASE_URL", DB_URL)
    reset_database(DB_URL)


TZ = ZoneInfo("America/Toronto")
SLOT = dt.datetime(2026, 12, 7, 3, 15, tzinfo=TZ)
RETRIEVED = dt.datetime(2026, 12, 7, 8, 0, tzinfo=dt.UTC)


def obs(series, day, value, vintage=None):
    return Observation("fred", series, day, value, RETRIEVED, vintage)


class FakeEcon:
    """Stands in for EconSeries: a dict of series id -> result."""

    def __init__(self, results):
        self.results, self.calls = results, []

    def observations(self, series_id, start, end, vintage=None):
        self.calls.append((series_id, start, end))
        return self.results[series_id]


def test_registered_but_not_scheduled_by_default():
    assert "econ_refresh" in REGISTRY
    assert REGISTRY["econ_refresh"].key(SLOT) == "econ_refresh:2026-12-07"


def test_window_defaults_and_backfill_bounds():
    params = {"slot": SLOT}
    start, end = econ._window(params)
    assert end == dt.date(2026, 12, 7) and start == dt.date(2026, 11, 23)
    s, e = econ._window({"slot": SLOT, "from": "2026-11-01", "to": "2026-11-30"})
    assert (s, e) == (dt.date(2026, 11, 1), dt.date(2026, 11, 30))
    with pytest.raises(ValueError):
        econ._window({"slot": SLOT, "from": "2026-12-02", "to": "2026-12-01"})


def test_scheduled_entry_point_fails_loudly_without_fred_key(monkeypatch):
    monkeypatch.delenv("FRED_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="FRED_API_KEY is not set"):
        REGISTRY["econ_refresh"].fn({"slot": SLOT})


@pytest.fixture
def conn(monkeypatch):
    if not DB_URL:
        pytest.skip("set PF_TEST_DATABASE_URL to a disposable Postgres 17 database")
    from pathlib import Path

    from alembic import command
    from alembic.config import Config

    monkeypatch.setenv("DATABASE_URL", DB_URL)
    root = Path(__file__).resolve().parents[1]
    cfg = Config(str(root / "app" / "migrations" / "alembic.ini"))
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    c = psycopg.connect(DB_URL.replace("postgresql+psycopg://", "postgresql://"))
    yield c
    c.execute("DELETE FROM econ.observations")  # so the next downgrade can drop series
    c.commit()
    c.close()


def _rows(conn):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT series_id, obs_date, value, vintage, source FROM econ.observations"
            " ORDER BY series_id, obs_date, vintage"
        )
        return cur.fetchall()


def test_refresh_writes_values_and_gaps_and_is_idempotent(conn):
    series = [
        r[0] for r in conn.execute("SELECT id FROM econ.series ORDER BY id").fetchall()
    ]
    assert series, "migration 0008 seeds econ.series"
    first = series[0]
    results = {s: Ok([]) for s in series}
    results[first] = Ok(
        [
            obs(first, dt.date(2026, 12, 1), Decimal("3.6250")),
            obs(first, dt.date(2026, 12, 2), None),  # source reported no value
        ]
    )
    fake = FakeEcon(results)
    params = {"slot": SLOT}
    counts = econ.refresh(conn, fake, params)
    assert counts["observations"] == 2 and counts["missing"] == 1
    assert counts["vintage_from_retrieval"] == 2
    rows = [r for r in _rows(conn) if r[0] == first]
    assert rows[0][2] == Decimal("3.6250") and rows[1][2] is None
    assert rows[0][3] == dt.date(2026, 12, 7) and rows[0][4] == "fred"

    econ.refresh(conn, fake, params)  # same window again: no duplicates
    assert len([r for r in _rows(conn) if r[0] == first]) == 2


def test_unavailable_series_is_transient_and_others_still_written(conn):
    series = [
        r[0] for r in conn.execute("SELECT id FROM econ.series ORDER BY id").fetchall()
    ]
    results = {s: Ok([]) for s in series}
    results[series[0]] = Err(ProviderError("fred", ErrorKind.UNAVAILABLE, "HTTP 503"))
    results[series[-1]] = Ok(
        [obs(series[-1], dt.date(2026, 12, 1), Decimal("1"), dt.date(2026, 12, 1))]
    )
    with pytest.raises(TransientError, match="unavailable"):
        econ.refresh(conn, FakeEcon(results), {"slot": SLOT})
    assert any(r[0] == series[-1] for r in _rows(conn))


def test_terms_error_stops_the_run(conn):
    series = [
        r[0] for r in conn.execute("SELECT id FROM econ.series ORDER BY id").fetchall()
    ]
    results = {s: Ok([]) for s in series}
    results[series[0]] = Err(ProviderError("fred", ErrorKind.TERMS, "disabled"))
    with pytest.raises(ProviderError):
        econ.refresh(conn, FakeEcon(results), {"slot": SLOT})


def test_series_the_facade_does_not_serve_are_counted_not_failed(conn):
    series = [
        r[0] for r in conn.execute("SELECT id FROM econ.series ORDER BY id").fetchall()
    ]
    results = {s: Ok([]) for s in series}
    results[series[0]] = Err(
        ProviderError("econ", ErrorKind.NOT_FOUND, "series not registered")
    )
    counts = econ.refresh(conn, FakeEcon(results), {"slot": SLOT})
    assert counts["series_not_served"] == 1
    assert counts["series_failed"] == 0
