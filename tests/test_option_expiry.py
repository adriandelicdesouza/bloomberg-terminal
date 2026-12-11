"""Option expiry rules (TRD, options): pure rules, and DB tests for the expiry writes.

Pure tests always run. The database tests run only when PF_TEST_DATABASE_URL names a
disposable, migrated Postgres 17 database. They roll back, so the database is left as
it was.
"""

import datetime as dt
import os
import uuid
from decimal import Decimal

import pytest

from app.api.option_expiry import (
    AUTO_EXERCISE_THRESHOLD,
    Action,
    intrinsic,
    is_in_the_money,
    next_business_day,
    settlement_action,
)

DB_URL = os.environ.get("PF_TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not DB_URL, reason="set PF_TEST_DATABASE_URL")
D = Decimal
EXPIRY = dt.date(2026, 12, 18)  # a Friday
NEXT = dt.date(2026, 12, 21)  # the Monday after


# ---- pure rules ------------------------------------------------------------------


def test_intrinsic_call_and_put():
    assert intrinsic("C", D("100"), D("105")) == D("5")
    assert intrinsic("C", D("100"), D("95")) == D("0")
    assert intrinsic("P", D("100"), D("95")) == D("5")
    assert intrinsic("P", D("100"), D("105")) == D("0")


def test_exactly_at_strike_is_out_of_the_money():
    assert not is_in_the_money("C", D("100"), D("100"))
    assert not is_in_the_money("P", D("100"), D("100"))
    assert intrinsic("C", D("100"), D("100")) == D("0")


def test_one_cent_in_the_money_is_in_the_money():
    assert is_in_the_money("C", D("100"), D("100.01"))
    assert is_in_the_money("P", D("100"), D("99.99"))


def test_out_of_the_money_expires_at_zero_on_expiry_day():
    action = settlement_action(
        style="American",
        right="C",
        strike=D("100"),
        spot=D("100"),
        expiry=EXPIRY,
        today=EXPIRY,
    )
    assert action is Action.EXPIRE_OTM


def test_itm_american_is_flagged_until_the_next_business_day():
    action = settlement_action(
        style="American",
        right="C",
        strike=D("100"),
        spot=D("110"),
        expiry=EXPIRY,
        today=EXPIRY,
    )
    assert action is Action.WAIT


def test_itm_american_auto_exercises_next_business_day_at_threshold():
    action = settlement_action(
        style="American",
        right="C",
        strike=D("100"),
        spot=D("100.01"),
        expiry=EXPIRY,
        today=NEXT,
    )
    assert action is Action.AUTO_EXERCISE


def test_itm_below_threshold_expires_after_the_next_business_day():
    assert AUTO_EXERCISE_THRESHOLD == D("0.01")
    action = settlement_action(
        style="American",
        right="P",
        strike=D("100"),
        spot=D("99.995"),
        expiry=EXPIRY,
        today=NEXT,
    )
    assert action is Action.EXPIRE_BELOW_THRESHOLD


def test_index_option_is_cash_settled_at_expiry_not_exercised():
    action = settlement_action(
        style="European",
        right="P",
        strike=D("5000"),
        spot=D("4900"),
        expiry=EXPIRY,
        today=EXPIRY,
    )
    assert action is Action.CASH_SETTLE


def test_index_option_out_of_the_money_expires():
    action = settlement_action(
        style="European",
        right="C",
        strike=D("5000"),
        spot=D("5000"),
        expiry=EXPIRY,
        today=EXPIRY,
    )
    assert action is Action.EXPIRE_OTM


def test_next_business_day_skips_weekend():
    assert next_business_day(dt.date(2026, 12, 18)) == dt.date(2026, 12, 21)
    assert next_business_day(dt.date(2026, 12, 17)) == dt.date(2026, 12, 18)


# ---- database ---------------------------------------------------------------------


@pytest.fixture
def db():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    eng = create_engine(DB_URL)
    session = sessionmaker(bind=eng, expire_on_commit=False)()
    try:
        yield session
    finally:
        session.rollback()
        session.close()
        eng.dispose()


def _seed_long_call(s, spot: str):
    """One equity, one call struck at 100, one long position, expiry-day close."""
    from sqlalchemy import text

    from app.api.db.models_pf import Account, Trade
    from app.api.db.models_ref import Instrument, OptionContract

    tag = uuid.uuid4().hex[:8]
    acct = Account(name=f"OPT-{tag}", base_currency="USD", is_active=True)
    und = Instrument(
        kind="equity",
        display_symbol=f"U{tag}",
        name="U",
        native_currency="USD",
        source="test",
    )
    s.add_all([acct, und])
    s.flush()
    opt = Instrument(
        kind="option",
        display_symbol=f"O{tag}",
        name="O",
        native_currency="USD",
        source="test",
    )
    s.add(opt)
    s.flush()
    s.add(
        OptionContract(
            instrument_id=opt.id,
            underlying_instrument_id=und.id,
            right="C",
            strike=D("100"),
            expiry=EXPIRY,
            style="American",
            multiplier=100,
            multiplier_basis="convention",
            source="test",
        )
    )
    s.add(
        Trade(
            account_id=acct.id,
            instrument_id=opt.id,
            side="buy",
            quantity=D("2"),
            price=D("3"),
            currency="USD",
            fees=D("1.30"),
            trade_date=dt.date(2026, 11, 2),
        )
    )
    s.execute(
        text(
            "INSERT INTO market.prices_daily "
            "(instrument_id, trade_date, close, currency, source, retrieved_at) "
            "VALUES (:i, :d, :c, 'USD', 'test', now())"
        ),
        {"i": und.id, "d": EXPIRY, "c": spot},
    )
    s.flush()
    return acct, opt


def _event_count(s, option_id) -> int:
    from sqlalchemy import text

    return s.execute(
        text("SELECT count(*) FROM pf.option_events WHERE option_instrument_id = :o"),
        {"o": option_id},
    ).scalar_one()


def _log_actions(s, option_id) -> list[str]:
    from sqlalchemy import text

    return list(
        s.execute(
            text(
                "SELECT action FROM pf.integrity_log "
                "WHERE actor = 'system:expiry' AND entity = 'option_event' "
                "AND after_value->>'option_instrument_id' = :o ORDER BY id"
            ),
            {"o": str(option_id)},
        ).scalars()
    )


@needs_db
def test_expiry_writes_one_row_and_one_log_row_and_is_idempotent(db):
    from app.api.option_expiry import run_expiry

    _acct, opt = _seed_long_call(db, "90")  # struck at 100, spot 90: out of the money
    first = run_expiry(db, EXPIRY)
    assert first.expired_otm == 1
    assert _event_count(db, opt.id) == 1
    assert _log_actions(db, opt.id) == ["expire"]
    again = run_expiry(db, EXPIRY)
    assert again.expired_otm == 0 and again.examined == 0
    assert _event_count(db, opt.id) == 1
    assert _log_actions(db, opt.id) == ["expire"]


@needs_db
def test_itm_american_is_flagged_not_settled_on_expiry_day(db):
    from app.api.option_expiry import run_expiry

    _acct, opt = _seed_long_call(db, "110")
    counts = run_expiry(db, EXPIRY)
    assert counts.itm_flagged == 1
    assert _event_count(db, opt.id) == 0


@needs_db
def test_itm_american_auto_exercises_on_the_next_business_day(db):
    from sqlalchemy import text

    from app.api.option_expiry import run_expiry

    _acct, opt = _seed_long_call(db, "110")
    counts = run_expiry(db, NEXT)
    assert counts.auto_exercised == 1
    kind = db.execute(
        text("SELECT event_kind FROM pf.option_events WHERE option_instrument_id = :o"),
        {"o": opt.id},
    ).scalar_one()
    assert kind == "exercise"
    assert _log_actions(db, opt.id) == ["auto_exercise"]
