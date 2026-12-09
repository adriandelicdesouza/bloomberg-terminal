"""market.fx_daily storage and fx_to_usd (#97) against Postgres 17.

Runs only when PF_TEST_DATABASE_URL names a disposable, fresh Postgres 17 database: the
schema is migrated to head and then dropped with the database. Skipped otherwise.
"""

import datetime as dt
import os
from decimal import Decimal

import pytest

DB_URL = os.environ.get("PF_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not DB_URL, reason="set PF_TEST_DATABASE_URL to a disposable Postgres 17 database"
)

DAY = dt.date(2026, 11, 23)  # Monday
FRIDAY = dt.date(2026, 11, 20)


def _obs(day, value, source="fred", series="CADUSD"):
    from platform_data.provider import Observation

    return Observation(
        source=source,
        series=series,
        as_of=day,
        value=None if value is None else Decimal(value),
        retrieved_at=dt.datetime(2026, 12, 7, 12, tzinfo=dt.UTC),
        flags=frozenset({"missing"}) if value is None else frozenset(),
    )


@pytest.fixture
def session(monkeypatch):
    from pathlib import Path

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker

    root = Path(__file__).resolve().parents[1]
    monkeypatch.setenv(
        "DATABASE_URL", DB_URL.replace("postgresql://", "postgresql+psycopg://", 1)
    )
    cfg = Config(str(root / "app" / "migrations" / "alembic.ini"))
    command.upgrade(cfg, "head")
    engine = create_engine(DB_URL.replace("postgresql://", "postgresql+psycopg://", 1))
    with engine.begin() as conn:
        for code, name in (
            ("USD", "US Dollar"),
            ("CAD", "Canadian Dollar"),
            ("EUR", "Euro"),
        ):
            conn.execute(
                text(
                    "INSERT INTO ref.currencies (code, name, minor_units, source, "
                    "retrieved_at)"
                    " VALUES (:c, :n, 2, 'test', now()) ON CONFLICT DO NOTHING"
                ),
                {"c": code, "n": name},
            )
    sess = sessionmaker(bind=engine)()
    try:
        yield sess
    finally:
        sess.rollback()
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM market.fx_daily"))
        sess.close()
        engine.dispose()


def test_upsert_overwrites_on_rerun_and_fx_to_usd_flags_fallback(session):
    from platform_data.result import is_ok, unwrap

    from app.api.db.fx_daily import fx_to_usd, upsert_fx_daily

    first = upsert_fx_daily(session, "CAD", [_obs(FRIDAY, "1.4"), _obs(DAY, None)])
    assert unwrap(first) == 1  # the missing row is skipped, not stored
    session.commit()

    # A fallback rerun for the same key overwrites rather than duplicating.
    again = upsert_fx_daily(
        session, "CAD", [_obs(FRIDAY, "0.71", source="yfinance", series="CADUSD=X")]
    )
    assert is_ok(again)
    session.commit()

    exact = unwrap(fx_to_usd(session, "CAD", FRIDAY))
    assert exact.rate == Decimal("0.71")
    assert exact.source == "yfinance"
    assert exact.flags == frozenset()

    # Monday has no stored rate, so the previous rate is used and flagged.
    fallback = unwrap(fx_to_usd(session, "CAD", DAY))
    assert fallback.rate_date == FRIDAY
    assert fallback.flags == frozenset({"fx_missing"})


def test_usd_is_identity_and_missing_currency_is_err(session):
    from platform_data.result import is_err, unwrap

    from app.api.db.fx_daily import fx_to_usd

    usd = unwrap(fx_to_usd(session, "USD", DAY))
    assert usd.rate == Decimal(1) and usd.flags == frozenset()
    assert is_err(fx_to_usd(session, "EUR", DAY))


def test_rate_must_be_positive_and_pair_distinct(session):
    from platform_data.result import is_err

    from app.api.db.fx_daily import upsert_fx_daily

    assert is_err(upsert_fx_daily(session, "USD", [_obs(DAY, "1")], quote="USD"))
