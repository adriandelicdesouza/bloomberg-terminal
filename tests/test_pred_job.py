"""pred_refresh job (#143): real Kalshi and Polymarket adapters over recorded fixtures
(httpx.MockTransport, no network). DB tests need PF_TEST_DATABASE_URL."""

import datetime as dt
import json
import os
import random
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import psycopg
import pytest
from platform_data.adapters.kalshi import KalshiSource
from platform_data.adapters.polymarket import RATE_LIMIT, PolymarketSource
from platform_data.provider import Observation
from platform_data.ratelimit import RateLimiter
from platform_data.retry import RetryPolicy

from app.worker import pred
from app.worker.jobs import REGISTRY, TransientError

DB_URL = os.environ.get("PF_TEST_DATABASE_URL")
FIX = Path(__file__).parents[1] / "packages/data/tests/adapters/fixtures/polymarket"
TZ = ZoneInfo("America/Toronto")
SLOT = dt.datetime(2026, 12, 7, 10, 30, tzinfo=TZ)
NOW = dt.datetime(2026, 12, 7, 15, 31, tzinfo=dt.UTC)
NO_RETRY = RetryPolicy(attempts=1, base_delay=0.0, max_delay=0.0)


@pytest.fixture(autouse=True)
def _clean_database(monkeypatch):
    if DB_URL:
        from tests.db_reset import reset_database

        monkeypatch.setenv("DATABASE_URL", DB_URL)
        reset_database(DB_URL)


def kalshi_market(ticker, price, event="KXFED-26DEC"):
    return {
        "ticker": ticker,
        "event_ticker": event,
        "status": "active",
        "last_price_dollars": price,
        "volume_fp": "10.00",
        "close_time": "2026-12-09T19:00:00Z",
    }


def kalshi(markets=(), status=200):
    def handler(request):
        if status != 200:
            return httpx.Response(status, content=b"{}")
        wanted = request.url.params.get("tickers", "").split(",")
        event = request.url.params.get("event_ticker")
        rows = [
            m for m in markets if m["ticker"] in wanted or m["event_ticker"] == event
        ]
        return httpx.Response(200, content=json.dumps({"markets": rows}).encode())

    return KalshiSource(
        transport=httpx.MockTransport(handler),
        retry=NO_RETRY,
        sleep=lambda _s: None,
        rng=random.Random(0),
        clock=lambda: NOW,
    )


def polymarket():
    events = (FIX / "fed_events_live.json").read_bytes()
    gamma = (FIX / "gamma_markets_ok.json").read_bytes()

    def handler(request):
        if request.url.path == "/events":
            return httpx.Response(200, content=events)
        offset = request.url.params.get("offset", "0")
        return httpx.Response(200, content=gamma if offset == "0" else b"[]")

    return PolymarketSource(
        transport=httpx.MockTransport(handler),
        retry=NO_RETRY,
        limiter=RateLimiter(RATE_LIMIT, sleep=lambda _s: None),
        sleep=lambda _s: None,
        rng=random.Random(0),
        clock=lambda: NOW,
    )


def test_registered_with_idempotency_key():
    assert REGISTRY["pred_refresh"].key(SLOT) == "pred_refresh:2026-12-07T10:30"


def test_backfill_window_is_capped_at_30_days():
    assert pred._window({"slot": SLOT}) is None
    got = pred._window({"slot": SLOT, "from": "2026-11-07", "to": "2026-12-07"})
    assert got == (dt.date(2026, 11, 7), dt.date(2026, 12, 7))
    with pytest.raises(ValueError, match="capped"):
        pred._window({"slot": SLOT, "from": "2026-11-06", "to": "2026-12-07"})
    with pytest.raises(ValueError, match="after"):
        pred._window({"slot": SLOT, "from": "2026-12-08", "to": "2026-12-07"})


def _obs(series, value):
    return Observation("kalshi", series, dt.date(2026, 12, 9), Decimal(value), NOW)


def test_kalshi_probabilities_from_thresholds():
    rows = [_obs("KXFED-26DEC-T3.75", "0.10"), _obs("KXFED-26DEC-T3.50", "0.90")]
    got = pred._kalshi_probs(rows, Decimal("3.75"))
    assert got == {
        "cut": Decimal("0.10"),
        "hold": Decimal("0.80"),
        "hike": Decimal("0.10"),
    }
    assert pred._kalshi_probs(rows, None)["cut"] is None  # target not stored
    assert pred._kalshi_probs(rows[:1], Decimal("3.75"))["hold"] is None
    crossed = [_obs("KXFED-26DEC-T3.75", "0.9"), _obs("KXFED-26DEC-T3.50", "0.1")]
    assert pred._kalshi_probs(crossed, Decimal("3.75"))["cut"] is None


def test_polymarket_probabilities_from_recorded_event():
    result = polymarket().fomc("December 2026")
    probs = pred._poly_probs(result.value)
    assert all(v is not None for v in probs.values())


@pytest.fixture
def conn(monkeypatch):
    if not DB_URL:
        pytest.skip("set PF_TEST_DATABASE_URL to a disposable Postgres 17 database")
    from alembic import command
    from alembic.config import Config

    monkeypatch.setenv("DATABASE_URL", DB_URL)
    cfg = Config(str(Path(__file__).parents[1] / "app/migrations/alembic.ini"))
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    c = psycopg.connect(DB_URL.replace("postgresql+psycopg://", "postgresql://"))
    yield c
    c.close()


def _register(conn, venue, market_id, event=None, code=None):
    row = conn.execute(
        "INSERT INTO econ.pred_markets"
        " (venue, market_id, event, title, linked_code, source)"
        " VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
        (venue, market_id, event, market_id, code, venue),
    ).fetchone()
    conn.commit()
    return row[0]


def _run_id(conn):
    conn.execute(
        "INSERT INTO jobs.definitions (name, schedule, enabled)"
        " VALUES ('pred_refresh', 'x', true) ON CONFLICT DO NOTHING"
    )
    row = conn.execute(
        "INSERT INTO jobs.runs (definition, status, idempotency_key, parameters)"
        " VALUES ('pred_refresh', 'running', 'k', '{}'::jsonb) RETURNING id"
    ).fetchone()
    conn.commit()
    return row[0]


def _one(conn, sql, args=()):
    return conn.execute(sql, args).fetchone()[0]


def test_refresh_is_idempotent_and_flags_missing_target(conn):
    kal = kalshi(
        [
            kalshi_market("KXFED-26DEC-T3.75", "0.0500"),
            kalshi_market("KXFED-26DEC-T3.50", "0.9000"),
        ]
    )
    k_id = _register(conn, "kalshi", "KXFED-26DEC-T3.75", "KXFED-26DEC", "WIRP")
    _register(conn, "polymarket", "no-such-market", "December 2026", "WIRP")
    params = {"slot": SLOT, "run_id": _run_id(conn)}
    counts = pred.refresh(conn, kal, polymarket(), params)
    assert counts["prices"] == 1 and counts["markets"] == 2
    assert _one(conn, "SELECT count(*) FROM econ.fomc_probabilities") == 2
    # No DFEDTARU stored: Kalshi probabilities are unavailable and flagged.
    assert (
        _one(conn, "SELECT p_cut FROM econ.fomc_probabilities WHERE source='kalshi'")
        is None
    )
    assert _one(conn, "SELECT count(*) FROM jobs.data_quality WHERE flag='missing'")
    pred.refresh(conn, kal, polymarket(), params)  # same slot: no duplicates
    assert _one(conn, "SELECT count(*) FROM econ.pred_prices") == 1
    assert _one(conn, "SELECT count(*) FROM econ.fomc_probabilities") == 2
    price = _one(
        conn, "SELECT yes_price FROM econ.pred_prices WHERE market_id=%s", (k_id,)
    )
    assert price == Decimal("0.05")


def test_venue_gap_flag_over_five_points(conn):
    conn.execute(
        "INSERT INTO econ.series (id, title, frequency, units, source)"
        " VALUES ('FRED:DFEDTARU', 't', 'daily', 'pct', 'fred')"
    )
    conn.execute(
        "INSERT INTO econ.observations (series_id, obs_date, value, vintage, source)"
        " VALUES ('FRED:DFEDTARU', '2026-12-01', 3.75, '2026-12-01', 'fred')"
    )
    conn.commit()
    # Kalshi: P(cut) = 1 - 0.40 = 0.60, far from Polymarket's recorded cut odds.
    kal = kalshi(
        [
            kalshi_market("KXFED-26DEC-T3.75", "0.0500"),
            kalshi_market("KXFED-26DEC-T3.50", "0.4000"),
        ]
    )
    _register(conn, "kalshi", "KXFED-26DEC-T3.75", "KXFED-26DEC", "WIRP")
    _register(conn, "polymarket", "x", "December 2026", "WIRP")
    params = {"slot": SLOT, "run_id": _run_id(conn)}
    counts = pred.refresh(conn, kal, polymarket(), params)
    k_cut = _one(
        conn, "SELECT p_cut FROM econ.fomc_probabilities WHERE source='kalshi'"
    )
    assert k_cut == Decimal("0.6")
    assert counts["venue_gap"] == 1
    gaps = "SELECT count(*) FROM jobs.data_quality WHERE flag='venue_gap'"
    assert _one(conn, gaps) == 1


def test_transient_error_still_writes_other_venue(conn):
    _register(conn, "kalshi", "KXFED-26DEC-T3.75")
    _register(conn, "polymarket", "gone")
    with pytest.raises(TransientError):
        pred.refresh(conn, kalshi(status=503), polymarket(), {"slot": SLOT})


def test_backfill_records_a_missing_flag_and_never_backdates(conn):
    _register(conn, "kalshi", "KXFED-26DEC-T3.75")
    kal = kalshi([kalshi_market("KXFED-26DEC-T3.75", "0.2000")])
    params = {
        "slot": SLOT,
        "run_id": _run_id(conn),
        "from": "2026-12-01",
        "to": "2026-12-05",
    }
    counts = pred.refresh(conn, kal, None, params)
    assert counts["backfill"] == 1
    assert _one(conn, "SELECT ts FROM econ.pred_prices") == SLOT.astimezone(dt.UTC)
    notes = (
        "SELECT count(*) FROM jobs.data_quality"
        " WHERE detail LIKE 'no venue price history%'"
    )
    assert _one(conn, notes) == 1
