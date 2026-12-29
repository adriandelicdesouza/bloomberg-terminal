"""chain_snapshot (#141): synthetic chains priced from a known flat vol, with fake
sources.

The pure tests need nothing. DB tests run only when PF_TEST_DATABASE_URL names a
disposable Postgres database. No test touches the network.
"""

import dataclasses
import datetime as dt
import math
import os
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from options_platform.domain import OptionType
from options_platform.pricing.bsm import bsm_price
from platform_data.provider import ErrorKind, Observation, ProviderError
from platform_data.records import OptionQuote
from platform_data.result import Err, Ok

from app.worker import chains
from app.worker.jobs import Job, execute, slot_key

DB_URL = os.environ.get("PF_TEST_DATABASE_URL")


@pytest.fixture(autouse=True)
def _clean_database(monkeypatch):
    """Start every test from a migrated, empty database (see tests/db_reset.py)."""
    if not DB_URL:
        return
    from tests.db_reset import reset_database

    monkeypatch.setenv("DATABASE_URL", DB_URL)
    reset_database(DB_URL)


needs_db = pytest.mark.skipif(not DB_URL, reason="set PF_TEST_DATABASE_URL")
ROOT = Path(__file__).resolve().parents[1]
TZ = ZoneInfo("America/Toronto")
SLOT = dt.datetime(2026, 12, 7, 17, 45, tzinfo=TZ)
DAY = SLOT.date()
RETRIEVED = dt.datetime(2026, 12, 7, 22, 45, tzinfo=dt.UTC)
SPOT, VOL, YIELD, RATE_PCT = 100.0, 0.25, 0.01, 4.0
EXPIRIES = [DAY + dt.timedelta(days=d) for d in (30, 60, 91, 182)]
STRIKES = [80 + 5 * i for i in range(9)]


def quote(expiry, strike, right, price, symbol="SPY"):
    p = Decimal(str(round(price, 4)))
    return OptionQuote(
        source="yfinance",
        underlying=symbol,
        occ_symbol=f"{symbol}{expiry:%y%m%d}{right}{int(strike * 1000):08d}",
        expiry=expiry,
        strike=Decimal(strike),
        right=right,
        bid=p - Decimal("0.01"),
        ask=p + Decimal("0.01"),
        last=p,
        volume=10,
        open_interest=100,
        implied_vol=Decimal("0.2"),
        last_trade_time=None,
        as_of=DAY,
        retrieved_at=RETRIEVED,
    )


def synthetic_chain(expiry, symbol="SPY"):
    years = (expiry - DAY).days / 365
    r = math.log1p(RATE_PCT / 100)
    out = []
    for k in STRIKES:
        for right, kind in (("C", OptionType.CALL), ("P", OptionType.PUT)):
            price = bsm_price(SPOT, k, years, r, VOL, kind, YIELD)
            out.append(quote(expiry, k, right, price, symbol))
    return out


class FakeChains:
    def __init__(self, errors=None):
        self.errors = errors or {}
        self.calls = []

    def expiries(self, symbol):
        if symbol in self.errors:
            return Err(self.errors[symbol])
        return Ok(EXPIRIES)

    def chain(self, symbol, expiry):
        self.calls.append((symbol, expiry))
        return Ok(synthetic_chain(expiry, symbol))


class FakeCurve:
    def __init__(self, fail=False):
        self.fail = fail

    def curve(self, curve_id, as_of):
        if self.fail:
            return Err(ProviderError("treasury", ErrorKind.NOT_FOUND, "no curve"))
        return Ok(
            [
                Observation(
                    source="treasury",
                    series=f"UST_PAR:{t}",
                    as_of=as_of,
                    value=Decimal(str(RATE_PCT)),
                    retrieved_at=RETRIEVED,
                )
                for t in ("1M", "3M", "6M", "1Y", "2Y")
            ]
        )


def test_tenor_months_reads_whole_months_only():
    assert chains.tenor_months("UST_PAR:3M") == 3
    assert chains.tenor_months("UST_PAR:10Y") == 120
    assert chains.tenor_months("UST_PAR:1.5M") is None


def test_rate_interpolates_linearly_and_is_flat_outside_the_curve():
    curve = [(0.25, 0.02), (1.0, 0.05)]
    assert chains.rate_at(curve, 0.1) == 0.02
    assert chains.rate_at(curve, 2.0) == 0.05
    assert chains.rate_at(curve, 0.625) == pytest.approx(0.035)


def test_fit_expiry_recovers_the_forward_and_the_flat_vol():
    expiry = EXPIRIES[1]
    years = (expiry - DAY).days / 365
    r = math.log1p(RATE_PCT / 100)
    fit = chains.fit_expiry(synthetic_chain(expiry), SPOT, years, r, expiry)
    assert fit.forward.forward == pytest.approx(
        SPOT * math.exp((r - YIELD) * years), rel=2e-3
    )
    assert len(fit.slice.strikes) >= 5
    assert all(iv == pytest.approx(VOL, abs=5e-3) for iv in fit.slice.ivs)


def test_fit_expiry_rejects_a_chain_with_too_few_two_sided_quotes():
    expiry = EXPIRIES[0]
    one_sided = [
        dataclasses.replace(q, bid=None) if q.right == "P" else q
        for q in synthetic_chain(expiry)
    ]
    with pytest.raises(ValueError):
        chains.fit_expiry(one_sided, SPOT, 30 / 365, 0.04, expiry)


# ---------------------------------------------------------------- DB tests


@pytest.fixture
def db(monkeypatch):
    import psycopg
    from alembic import command
    from alembic.config import Config

    monkeypatch.setenv("DATABASE_URL", DB_URL)
    cfg = Config(str(ROOT / "app" / "migrations" / "alembic.ini"))
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    conn = psycopg.connect(DB_URL.replace("postgresql+psycopg://", "postgresql://"))
    conn.execute(
        "INSERT INTO ref.currencies (code, name, minor_units, source, retrieved_at)"
        " VALUES ('USD','US Dollar',2,'test',now()) ON CONFLICT (code) DO NOTHING"
    )
    # The migrations seed SPY and QQQ as ETFs. Deactivate them so the universe is the
    # one SPY equity these tests create.
    conn.execute("UPDATE ref.instruments SET is_active = false WHERE kind = 'etf'")
    conn.execute(
        "INSERT INTO ref.instruments (kind, display_symbol, name, native_currency,"
        " source, retrieved_at) VALUES ('equity','SPY','SPDR S&P "
        "500','USD','test',now())"
    )
    conn.execute(
        "INSERT INTO market.prices_daily (instrument_id, trade_date, close, source,"
        " retrieved_at, currency) SELECT id, %s, 100, 'test', now(), 'USD'"
        " FROM ref.instruments WHERE display_symbol='SPY' AND kind = 'equity'",
        (DAY,),
    )
    conn.execute(
        "INSERT INTO jobs.definitions (name, schedule) VALUES ('chain_snapshot', '45 "
        "17 * * 1-5')"
    )
    conn.commit()
    yield conn
    conn.close()


def _count(conn, table):
    return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def _job(fake_chains=None, curve=None):
    sources = chains.ChainSources(
        chains=fake_chains or FakeChains(), curve=curve or FakeCurve()
    )
    return Job(
        chains.NAME,
        chains.make_job(lambda: sources, env={}),
        slot_key(chains.NAME, "day"),
    )


@needs_db
def test_job_stores_chain_surface_grid_and_metrics_once(db):
    job = _job()
    assert execute(db, job, SLOT).status == "succeeded"
    assert (
        _count(db, "market.option_chain_snapshots") == len(EXPIRIES) * len(STRIKES) * 2
    )
    assert _count(db, "ref.option_contracts") == len(EXPIRIES) * len(STRIKES) * 2
    assert _count(db, "market.vol_surfaces") == 1
    assert _count(db, "market.vol_surface_inputs") == len(EXPIRIES)
    assert _count(db, "market.vol_grid_daily") > 0
    assert _count(db, "market.yield_curves") == 5
    iv30 = db.execute("SELECT iv30 FROM market.vol_metrics_daily").fetchone()[0]
    assert float(iv30) == pytest.approx(VOL, abs=0.01)
    rate = db.execute(
        "SELECT min(rate), max(rate) FROM market.vol_surface_inputs"
    ).fetchone()
    assert all(r is not None for r in rate)
    assert db.execute("SELECT count(*) FROM jobs.data_quality").fetchone()[0] >= 2


@needs_db
def test_rerun_of_the_same_slot_is_skipped_and_writes_nothing(db):
    job = _job()
    assert execute(db, job, SLOT).status == "succeeded"
    before = _count(db, "market.option_chain_snapshots")
    assert execute(db, job, SLOT).status == "skipped"
    assert _count(db, "market.option_chain_snapshots") == before
    assert _count(db, "market.vol_surfaces") == 1


@needs_db
def test_without_a_curve_the_chain_is_kept_but_no_surface_is_built(db):
    job = _job(curve=FakeCurve(fail=True))
    assert execute(db, job, SLOT).status == "succeeded"
    assert _count(db, "market.option_chain_snapshots") > 0
    assert _count(db, "market.vol_surfaces") == 0
    flags = [r[0] for r in db.execute("SELECT flag FROM jobs.data_quality").fetchall()]
    assert "missing" in flags


@needs_db
def test_a_missing_curve_falls_back_to_the_latest_stored_one(db):
    for months in (1, 3, 6, 12, 24):
        db.execute(
            "INSERT INTO market.yield_curves (curve_id, curve_date, tenor_months, rate,"
            " source, retrieved_at) VALUES ('UST_PAR', %s, %s, %s, 'test', now())",
            (DAY - dt.timedelta(days=1), months, RATE_PCT),
        )
    db.commit()
    job = _job(curve=FakeCurve(fail=True))
    assert execute(db, job, SLOT).status == "succeeded"
    assert _count(db, "market.vol_surfaces") == 1
    flags = [r[0] for r in db.execute("SELECT flag FROM jobs.data_quality").fetchall()]
    assert "stale_curve" in flags


@needs_db
def test_no_listed_options_is_a_flagged_gap_not_a_failure(db):
    err = ProviderError("yfinance", ErrorKind.NOT_FOUND, "no options")
    job = _job(fake_chains=FakeChains(errors={"SPY": err}))
    assert execute(db, job, SLOT).status == "succeeded"
    assert _count(db, "market.option_chain_snapshots") == 0


@needs_db
def test_chain_universe_excludes_index_and_crypto(db):
    db.execute(
        "INSERT INTO ref.instruments (kind, display_symbol, name, native_currency,"
        " source, retrieved_at) VALUES ('index','^GSPC','S&P 500','USD','test',now()),"
        " ('crypto','BTC-USD','Bitcoin','USD','test',now())"
    )
    db.commit()
    from app.worker import prices

    loaded = {s for _, s, _ in prices.load_universe(db, {}).instruments}
    assert {"^GSPC", "BTC-USD"} <= loaded
    symbols = {s for _, s, _ in chains._chain_universe(db, {})}
    assert "SPY" in symbols
    assert not symbols & {"^GSPC", "BTC-USD"}
