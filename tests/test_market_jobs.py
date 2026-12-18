"""Daily market jobs (#138 prices and FX, #140 NAV revalue) with a fake clock and fake
sources. Pure tests need no database. DB tests run only when PF_TEST_DATABASE_URL names
a disposable Postgres 17 database (migrated to head). No test touches the network.
"""

import datetime as dt
import os
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from platform_data.provider import ErrorKind, Observation, ProviderError
from platform_data.result import Err, Ok

from app.worker import prices, revalue
from app.worker.jobs import TransientError, execute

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
UTC_NOW = dt.datetime(2026, 12, 7, 17, 30, tzinfo=TZ)  # fake clock: after the close
RETRIEVED = dt.datetime(2026, 12, 7, 22, 30, tzinfo=dt.UTC)


def obs(day, value, symbol="SPY", flags=frozenset()):
    return Observation(
        source="yfinance",
        series=symbol,
        as_of=day,
        value=None if value is None else Decimal(value),
        retrieved_at=RETRIEVED,
        flags=frozenset(flags),
    )


class FakePrices:
    """Recorded-style responses: one close per day, per symbol. No network."""

    def __init__(self, closes=None, errors=None):
        self.closes = closes or {}
        self.errors = errors or {}
        self.calls = []

    def daily(self, instrument, start, end):
        self.calls.append((instrument, start, end))
        if instrument in self.errors:
            return Err(self.errors[instrument])
        out = []
        day = start
        while day <= end:
            value = self.closes.get(instrument, {}).get(day, "100.5")
            out.append(obs(day, value, instrument, {"unofficial", "delayed"}))
            day += dt.timedelta(days=1)
        return Ok(out)


class FakeFx:
    def __init__(self, errors=None):
        self.errors = errors or {}
        self.calls = []

    def daily(self, base, quote, start, end):
        self.calls.append((base, quote, start, end))
        if base in self.errors:
            return Err(self.errors[base])
        out, day = [], start
        while day <= end:
            out.append(obs(day, "1.37", f"{base}{quote}"))
            day += dt.timedelta(days=1)
        return Ok(out)


class FakeCursor:
    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self.conn.statements.append((sql, params))
        self._rows = self.conn.universe if "ref.instruments" in sql else []

    def fetchall(self):
        return self._rows

    def executemany(self, sql, rows):
        self.conn.writes.append((sql, list(rows)))


class FakeConn:
    """Stands in for psycopg: records SQL and returns a canned universe."""

    def __init__(self, universe):
        self.universe = universe
        self.statements = []
        self.writes = []

    def cursor(self):
        return FakeCursor(self)


UNIVERSE = [(1, "SPY", "USD"), (2, "SHOP.TO", "CAD")]


def sources(prices_src=None, fx_src=None):
    return prices.MarketSources(
        prices=prices_src or FakePrices(), fx=fx_src or FakeFx()
    )


# ---------------------------------------------------------------- prices (#138)


def test_default_window_is_lookback_ending_on_slot_date():
    params = {"slot": UTC_NOW}
    start, end = prices.window(params, {})
    assert end == dt.date(2026, 12, 7)
    assert start == dt.date(2026, 11, 30)  # 7 days


def test_backfill_window_uses_from_and_to():
    params = {"slot": UTC_NOW, "from": "2026-11-01", "to": "2026-11-30"}
    assert prices.window(params, {}) == (dt.date(2026, 11, 1), dt.date(2026, 11, 30))


def test_backfill_rejects_inverted_range():
    with pytest.raises(ValueError):
        prices.window({"slot": UTC_NOW, "from": "2026-12-01", "to": "2026-11-01"}, {})


def test_run_writes_prices_and_fx_with_provenance_and_flags():
    conn = FakeConn(UNIVERSE)
    fake_prices, fake_fx = FakePrices(), FakeFx()
    counts = prices.run_prices_fx(
        conn, sources(fake_prices, fake_fx), {"slot": UTC_NOW, "run_id": 9}, {}
    )
    assert counts["instruments"] == 2
    assert counts["prices"] == 16  # 2 symbols x 8 days (7-day lookback, inclusive)
    # CAD (held) and EUR (always fetched for the PORT strip's EURUSD) x 8 days.
    assert counts["fx"] == 16
    assert counts["missing"] == 0
    assert [c[0] for c in fake_fx.calls] == ["CAD", "EUR"]
    price_writes = [w for w in conn.writes if "prices_daily" in w[0]][0][1]
    iid, first, value, source, retrieved, ccy = price_writes[0]
    assert (iid, value, source, retrieved, ccy) == (
        1,
        Decimal("100.5"),
        "yfinance",
        RETRIEVED,
        "USD",
    )
    # provider flags are recorded for the run, never dropped
    flag_writes = [w for w in conn.writes if "data_quality" in w[0]][0][1]
    assert {f[2] for f in flag_writes} == {"unofficial", "delayed"}
    assert all(f[0] == 9 for f in flag_writes)


def test_not_found_is_a_flagged_gap_not_a_failure():
    err = ProviderError("yfinance", ErrorKind.NOT_FOUND, "unknown symbol")
    conn = FakeConn(UNIVERSE)
    counts = prices.run_prices_fx(
        conn,
        sources(FakePrices(errors={"SHOP.TO": err})),
        {"slot": UTC_NOW, "run_id": 1},
        {},
    )
    assert counts["missing"] == 1
    assert counts["prices"] == 8  # SPY still written
    flags = [w for w in conn.writes if "data_quality" in w[0]][0][1]
    assert any(f[2] == "missing" and "SHOP.TO" in f[3] for f in flags)


@pytest.mark.parametrize("kind", [ErrorKind.UNAVAILABLE, ErrorKind.RATE_LIMITED])
def test_transient_provider_error_is_retryable(kind):
    err = ProviderError("yfinance", kind, "down")
    with pytest.raises(TransientError):
        prices.run_prices_fx(
            FakeConn(UNIVERSE),
            sources(FakePrices(errors={"SPY": err})),
            {"slot": UTC_NOW},
            {},
        )


@pytest.mark.parametrize("kind", [ErrorKind.TERMS, ErrorKind.BAD_DATA])
def test_terms_and_bad_data_fail_without_retry(kind):
    err = ProviderError("yfinance", kind, "no")
    with pytest.raises(ProviderError) as excinfo:
        prices.run_prices_fx(
            FakeConn(UNIVERSE),
            sources(FakePrices(errors={"SPY": err})),
            {"slot": UTC_NOW},
            {},
        )
    assert not isinstance(excinfo.value, TransientError)


def test_missing_close_is_skipped_and_flagged():
    conn = FakeConn(UNIVERSE)
    counts = prices.run_prices_fx(
        conn,
        sources(FakePrices(closes={"SPY": {dt.date(2026, 12, 7): None}})),
        {"slot": UTC_NOW, "run_id": 2},
        {},
    )
    assert counts["missing"] == 1
    assert counts["prices"] == 15  # SPY 7 closes + SHOP.TO 8 closes


def test_universe_is_exactly_trades_watchlist_and_benchmarks_in_sql():
    conn = FakeConn([])
    prices.load_universe(conn, {"PRICE_BENCHMARKS": "SPY,QQQ"})
    sql, params = conn.statements[0]
    assert "pf.trades" in sql and "pf.watchlist" in sql
    assert "kind IN ('index', 'crypto')" in sql
    # Benchmarks plus the sector ETFs (#661), as one list.
    from app.market_symbols import SECTOR_SYMBOLS

    assert set(params[0]) == {"SPY", "QQQ"} | SECTOR_SYMBOLS


# ---------------------------------------------------------------- revalue (#140)


def test_dates_expands_a_backfill_range_in_order():
    days = revalue.dates({"slot": UTC_NOW, "from": "2026-11-01", "to": "2026-11-30"})
    assert len(days) == 30
    assert days[0] == dt.date(2026, 11, 1) and days[-1] == dt.date(2026, 11, 30)


def test_dates_defaults_to_slot_day():
    assert revalue.dates({"slot": UTC_NOW}) == [dt.date(2026, 12, 7)]


def test_dates_overnight_tue_to_sat_stamps_prior_weekday():
    tz = ZoneInfo("America/Toronto")
    tue_445 = dt.datetime(2026, 12, 8, 4, 45, tzinfo=tz)
    sat_445 = dt.datetime(2026, 12, 12, 4, 45, tzinfo=tz)
    assert revalue.dates({"slot": tue_445}) == [dt.date(2026, 12, 7)]
    assert revalue.dates({"slot": sat_445}) == [dt.date(2026, 12, 11)]


def test_revalue_refuses_inverted_range():
    with pytest.raises(ValueError):
        revalue.dates({"slot": UTC_NOW, "from": "2026-12-02", "to": "2026-12-01"})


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
        "INSERT INTO ref.currencies (code, name, minor_units, source, retrieved_at) "
        "VALUES"
        " ('USD','US Dollar',2,'test',now()), ('CAD','Canadian Dollar',2,'test',now())"
        " ON CONFLICT (code) DO NOTHING"
    )
    # The migrations seed SPY and QQQ as ETFs. Deactivate them so the universe is only
    # the equities these tests create.
    conn.execute("UPDATE ref.instruments SET is_active = false WHERE kind = 'etf'")
    conn.execute(
        "INSERT INTO ref.instruments (kind, display_symbol, name, native_currency,"
        " source, retrieved_at) VALUES ('equity','SPY','SPDR S&P "
        "500','USD','test',now())"
    )
    conn.execute(
        "INSERT INTO jobs.definitions (name, schedule) VALUES"
        " ('prices_fx_daily', '30 17 * * 1-5'), ('revalue_rescore', '0 23 * * 1-5'),"
        " ('filings_check', '0 19 * * 1-5')"
    )
    conn.commit()
    yield conn
    conn.close()


def _count(conn, table):
    return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def _spy_count(conn):
    """Daily rows for SPY only: the universe now also carries indices and sectors."""
    return conn.execute(
        "SELECT count(*) FROM market.prices_daily p"
        " JOIN ref.instruments i ON i.id = p.instrument_id"
        " WHERE i.display_symbol = 'SPY'"
    ).fetchone()[0]


@needs_db
def test_prices_job_rerun_same_slot_is_noop_and_writes_no_duplicates(db):
    job = prices.make_job(lambda: sources())
    from app.worker.jobs import Job, slot_key

    j = Job(prices.NAME, job, slot_key(prices.NAME, "day"))
    assert execute(db, j, UTC_NOW).status == "succeeded"
    assert _spy_count(db) == 8  # SPY, 8 days
    first = _count(db, "market.prices_daily")
    assert execute(db, j, UTC_NOW).status == "skipped"
    assert _count(db, "market.prices_daily") == first


@needs_db
def test_prices_backfill_30_day_window_loads_every_day_once(db):
    from app.worker.jobs import Job, slot_key

    j = Job(
        prices.NAME, prices.make_job(lambda: sources()), slot_key(prices.NAME, "day")
    )
    out = execute(db, j, UTC_NOW, {"from": "2026-11-08", "to": "2026-12-07"})
    assert out.status == "succeeded"
    assert _spy_count(db) == 30
    total = _count(db, "market.prices_daily")
    # re-running the same window (different slot key) rewrites, does not duplicate
    out2 = execute(
        db,
        Job(
            prices.NAME,
            prices.make_job(lambda: sources()),
            slot_key(prices.NAME, "day"),
        ),
        UTC_NOW + dt.timedelta(days=1),
        {"from": "2026-11-08", "to": "2026-12-07"},
    )
    assert out2.status == "succeeded"
    assert _spy_count(db) == 30
    assert _count(db, "market.prices_daily") == total


@pytest.fixture
def pf_db(db):
    db.execute(
        "INSERT INTO pf.accounts (name, base_currency, is_active) VALUES "
        "('MAIN','USD',true)"
    )
    db.execute(
        "INSERT INTO ref.instruments (kind, display_symbol, name, native_currency,"
        " source, retrieved_at) VALUES ('equity','QQQ','Invesco "
        "QQQ','USD','test',now())"
    )
    spy = db.execute(
        "SELECT id FROM ref.instruments WHERE display_symbol='SPY' AND kind = 'equity'"
    ).fetchone()[0]
    acct = db.execute("SELECT id FROM pf.accounts WHERE name='MAIN'").fetchone()[0]
    db.execute(
        "INSERT INTO pf.trades (account_id, instrument_id, side, quantity, price, "
        "currency,"
        " fees, trade_date)"
        " VALUES (%s, %s, 'buy', 10, 100, 'USD', 0, '2026-12-01')",
        (acct, spy),
    )
    for day, close in (("2026-12-01", "100"), ("2026-12-07", "110")):
        db.execute(
            "INSERT INTO market.prices_daily (instrument_id, trade_date, close, "
            "currency,"
            " source, retrieved_at) VALUES (%s, %s, %s, 'USD', 'test', now())",
            (spy, day, close),
        )
    db.commit()
    return db


@pytest.fixture(autouse=True)
def _no_live_valuation(monkeypatch):
    """No test reaches SEC, Yahoo or FRED: valuation is unavailable unless faked."""
    from app.api.valuation.assumptions import Unavailable

    def refuse(*_a, **_k):
        raise Unavailable("no recorded provider data in this test")

    monkeypatch.setattr(revalue, "get_bundle", refuse)


@needs_db
def test_unvaluable_equity_is_flagged_and_nav_rows_are_kept(pf_db):
    out = _revalue_run(pf_db, {"from": "2026-12-06", "to": "2026-12-07"})
    assert out.status == "succeeded"
    assert _count(pf_db, "pf.nav_daily") == 2
    assert _count(pf_db, "val.runs") == 0 and _count(pf_db, "val.audit") == 0
    flag = pf_db.execute(
        "SELECT detail FROM jobs.data_quality WHERE flag = 'missing' "
        "AND instrument_id IS NOT NULL"
    ).fetchone()
    assert flag is not None and "valuation unavailable" in flag[0]
    counts = pf_db.execute(
        "SELECT counts FROM jobs.runs WHERE id = %s", (out.run_id,)
    ).fetchone()[0]
    assert counts["valued"] == 0 and counts["unavailable"] == 1


@needs_db
def test_nav_only_skips_the_valuation_step(pf_db):
    out = _revalue_run(pf_db, {"to": "2026-12-07", "nav_only": True})
    assert out.status == "succeeded"
    assert _count(pf_db, "pf.nav_daily") == 1
    assert (
        pf_db.execute(
            "SELECT count(*) FROM jobs.data_quality WHERE flag = 'missing' "
            "AND instrument_id IS NOT NULL"
        ).fetchone()[0]
        == 0
    )


def _revalue_run(db, params):
    from app.worker.jobs import Job, slot_key

    j = Job(
        revalue.NAME,
        revalue.make_job(lambda: _session(db)),
        slot_key(revalue.NAME, "day"),
    )
    return execute(db, j, UTC_NOW, params)


def _session(db):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    engine = create_engine(
        "postgresql+psycopg://",
        creator=lambda: __import__("psycopg").connect(
            DB_URL.replace("postgresql+psycopg://", "postgresql://")
        ),
    )
    return Session(engine)


@needs_db
def test_nav_rows_follow_the_portfolio_identity_and_rerun_is_noop(pf_db):
    out = _revalue_run(pf_db, {"from": "2026-12-01", "to": "2026-12-07"})
    assert out.status == "succeeded"
    rows = pf_db.execute(
        "SELECT as_of_date, nav_usd, total_pnl_usd, day_pnl_usd FROM pf.nav_daily "
        "ORDER BY as_of_date"
    ).fetchall()
    assert len(rows) == 7
    first, last = rows[0], rows[-1]
    assert first[1] == Decimal("0") and first[2] == Decimal("0")
    # Bought 10 at 100 (cash -1000), marked at 110 on the last day: NAV = P&L = 100.
    assert last[1] == Decimal("100") and last[2] == Decimal("100")
    assert last[3] == Decimal("100")  # day change from the 12-06 NAV of 0
    assert (
        _revalue_run(pf_db, {"from": "2026-12-01", "to": "2026-12-07"}).status
        == "skipped"
    )
    assert pf_db.execute("SELECT count(*) FROM pf.nav_daily").fetchone()[0] == 7


@needs_db
def test_position_without_any_close_is_unavailable_not_guessed(pf_db):
    qqq = pf_db.execute(
        "SELECT id FROM ref.instruments WHERE display_symbol='QQQ'"
    ).fetchone()[0]
    acct = pf_db.execute("SELECT id FROM pf.accounts WHERE name='MAIN'").fetchone()[0]
    pf_db.execute(
        "INSERT INTO pf.trades (account_id, instrument_id, side, quantity, price, "
        "currency,"
        " fees, trade_date)"
        " VALUES (%s, %s, 'buy', 5, 50, 'USD', 0, '2026-12-02')",
        (acct, qqq),
    )
    pf_db.commit()
    out = _revalue_run(pf_db, {"from": "2026-12-02", "to": "2026-12-02"})
    assert out.status == "succeeded"
    assert pf_db.execute("SELECT count(*) FROM pf.nav_daily").fetchone()[0] == 0
    flags = pf_db.execute(
        "SELECT flag FROM jobs.data_quality WHERE run_id = %s", (out.run_id,)
    ).fetchall()
    assert ("missing",) in flags


# ---------------------------------------------------------------- filings (#139)

from app.worker import filings  # noqa: E402


class FakeFilings:
    """Recorded-style SEC submissions: domain Observations, one per filing. No
    network."""

    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    def submissions(self, cik):
        self.calls.append(cik)
        return Ok(
            [
                Observation(
                    source="sec",
                    series=f"filing:{form}:{acc}",
                    as_of=day,
                    value=None,
                    retrieved_at=RETRIEVED,
                    flags=frozenset({"meta_only"}),
                )
                for form, acc, day in self.rows
            ]
        )


def test_parse_filing_reads_form_accession_and_date():
    o = Observation(
        source="sec",
        series="filing:10-K:0000320193-26-000008",
        as_of=dt.date(2026, 10, 30),
        value=None,
        retrieved_at=RETRIEVED,
    )
    assert filings.parse_filing(o) == (
        "10-K",
        "0000320193-26-000008",
        dt.date(2026, 10, 30),
    )
    bad = Observation(
        source="sec",
        series="frame:x",
        as_of=dt.date(2026, 1, 1),
        value=None,
        retrieved_at=RETRIEVED,
    )
    assert filings.parse_filing(bad) is None


def test_filings_job_needs_a_user_agent(monkeypatch):
    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    with pytest.raises(RuntimeError, match="SEC_USER_AGENT"):
        filings.sec_source()


@needs_db
def test_filings_diff_inserts_only_new_accessions(db):
    spy = db.execute(
        "SELECT id FROM ref.instruments WHERE display_symbol='SPY' AND kind = 'equity'"
    ).fetchone()[0]
    db.execute(
        "INSERT INTO ref.instrument_identifiers (instrument_id, scheme, value, "
        "valid_from,"
        " source, retrieved_at) VALUES (%s, 'cik', '320193', '2020-01-01', 'test', "
        "now())",
        (spy,),
    )
    db.commit()
    from app.worker.jobs import Job, slot_key

    rows = [
        ("10-K", "0000320193-26-000001", dt.date(2026, 10, 30)),
        ("10-Q", "0000320193-26-000002", dt.date(2026, 8, 1)),
    ]
    src = FakeFilings(rows)
    job = Job(
        filings.NAME, filings.make_job(lambda: src), slot_key(filings.NAME, "day")
    )
    first = execute(db, job, UTC_NOW)
    assert first.status == "succeeded"
    assert db.execute("SELECT count(*) FROM source.filings").fetchone()[0] == 2
    flags = db.execute(
        "SELECT flag FROM jobs.data_quality WHERE run_id = %s", (first.run_id,)
    ).fetchall()
    assert flags == [("filing_new",)]
    # next day: same submissions plus one new filing
    rows.append(("8-K", "0000320193-26-000003", dt.date(2026, 12, 6)))
    second = execute(db, job, UTC_NOW + dt.timedelta(days=1))
    assert second.status == "succeeded"
    assert db.execute("SELECT count(*) FROM source.filings").fetchone()[0] == 3
    assert db.execute(
        "SELECT instrument_id, source FROM source.filings LIMIT 1"
    ).fetchone() == (spy, "sec")


class FakeFilingsWithAddress(FakeFilings):
    """As FakeFilings, plus the SEC business address (#271)."""

    def __init__(self, rows, address):
        super().__init__(rows)
        self.address = address

    def submissions_with_address(self, cik):
        from platform_data.adapters.sec import BusinessAddress

        res = self.submissions(cik)
        return Ok(
            (
                res.value,
                BusinessAddress(
                    street1=self.address["street1"],
                    street2=None,
                    city=self.address["city"],
                    state_or_country=self.address["state"],
                    state_or_country_description=None,
                    zip_code=self.address["zip"],
                ),
            )
        )


@needs_db
def test_filings_load_writes_one_hq_sec_row_per_instrument(db):
    spy = db.execute(
        "SELECT id FROM ref.instruments WHERE display_symbol='SPY' AND kind = 'equity'"
    ).fetchone()[0]
    db.execute(
        "INSERT INTO ref.instrument_identifiers"
        " (instrument_id, scheme, value, valid_from, source, retrieved_at)"
        " VALUES (%s, 'cik', '320193', '2020-01-01', 'test', now())",
        (spy,),
    )
    db.commit()
    from app.worker.jobs import Job, slot_key

    rows = [("10-K", "0000320193-26-000001", dt.date(2026, 10, 30))]
    address = {
        "street1": "1 INFINITE LOOP",
        "city": "CUPERTINO",
        "state": "CA",
        "zip": "95014",
    }
    src = FakeFilingsWithAddress(rows, address)
    job = Job(
        filings.NAME, filings.make_job(lambda: src), slot_key(filings.NAME, "day")
    )
    assert execute(db, job, UTC_NOW).status == "succeeded"
    assert execute(db, job, UTC_NOW + dt.timedelta(days=1)).status == "succeeded"
    hq = db.execute(
        "SELECT instrument_id, street1, city, state_or_country, as_of, source"
        " FROM ref.instrument_locations WHERE kind = 'hq_sec'"
    ).fetchall()
    assert hq == [
        (spy, "1 INFINITE LOOP", "CUPERTINO", "CA", dt.date(2026, 10, 30), "sec_edgar")
    ]


def test_api_database_url_composed_from_pg_env_and_password_file(monkeypatch, tmp_path):
    from app.api.deps import database_url

    pw = tmp_path / "pw"
    pw.write_text("s3cret-test\n", encoding="utf-8")
    monkeypatch.delenv("PF_DATABASE_URL", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("PGPASSWORD_FILE", str(pw))
    monkeypatch.setenv("PGHOST", "db")
    monkeypatch.setenv("PGUSER", "platform")
    monkeypatch.setenv("PGDATABASE", "platform")
    assert (
        database_url() == "postgresql+psycopg://platform:s3cret-test@db:5432/platform"
    )


def test_api_database_url_explicit_env_wins(monkeypatch):
    from app.api.deps import database_url

    monkeypatch.setenv("PF_DATABASE_URL", "postgresql+psycopg://x:y@h/d")
    assert database_url() == "postgresql+psycopg://x:y@h/d"


def _filings_setup(db):
    spy = db.execute(
        "SELECT id FROM ref.instruments WHERE display_symbol='SPY' AND kind = 'equity'"
    ).fetchone()[0]
    db.execute(
        "INSERT INTO ref.instrument_identifiers (instrument_id, scheme, value, "
        "valid_from, source, retrieved_at) "
        "VALUES (%s, 'cik', '320193', '2020-01-01', 'test', now())",
        (spy,),
    )
    db.commit()


_FILING_ROWS = [
    ("8-K", "0000320193-26-000010", dt.date(2026, 12, 8)),
    ("10-Q", "0000320193-26-000011", dt.date(2026, 12, 1)),
    ("10-K", "0000320193-26-000012", dt.date(2026, 11, 20)),
    ("8-K", "0000320193-26-000013", dt.date(2026, 10, 1)),
]


def _filings_job(src):
    from app.worker.jobs import Job, slot_key

    return Job(
        filings.NAME, filings.make_job(lambda: src), slot_key(filings.NAME, "day")
    )


@needs_db
def test_filings_three_day_run_does_not_duplicate(db):
    _filings_setup(db)
    job = _filings_job(FakeFilings(list(_FILING_ROWS)))
    for n in range(3):
        out = execute(db, job, UTC_NOW + dt.timedelta(days=n))
        assert out.status == "succeeded"
    assert db.execute("SELECT count(*) FROM source.filings").fetchone()[0] == 4
    assert (
        db.execute("SELECT count(DISTINCT accession) FROM source.filings").fetchone()[0]
        == 4
    )


@needs_db
def test_filings_backfill_window_filters_by_filed_date(db):
    _filings_setup(db)
    job = _filings_job(FakeFilings(list(_FILING_ROWS)))
    window = dict([("from", "2026-11-12"), ("to", "2026-12-12")])
    out = execute(db, job, UTC_NOW, window)
    assert out.status == "succeeded"
    got = {r[0] for r in db.execute("SELECT accession FROM source.filings").fetchall()}
    assert got == {f[1] for f in _FILING_ROWS[:3]}
    execute(db, job, UTC_NOW + dt.timedelta(days=1), dict([("from", "2026-11-12")]))
    assert db.execute("SELECT count(*) FROM source.filings").fetchone()[0] == 3


def test_filings_window_rejects_inverted_range():
    with pytest.raises(ValueError, match="after"):
        filings.filing_window(dict([("from", "2026-12-12"), ("to", "2026-12-01")]))
    assert filings.filing_window({}) == (None, None)
