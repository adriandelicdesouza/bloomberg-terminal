"""Intraday option mark refresh (#674). Pure tests: no database, no network."""

import datetime as dt
from decimal import Decimal

import pytest

from app.api import option_marks
from app.worker import option_marks_intraday
from tests.test_option_marks import _FakeSession, _sample_objects


def test_job_does_nothing_outside_regular_hours(monkeypatch):
    def boom(*_a, **_k):
        raise AssertionError("no database or chain fetch outside market hours")

    monkeypatch.setattr(option_marks_intraday, "_session", boom, raising=False)
    job = option_marks_intraday.make_job(chains=object(), quote_fetch=boom)
    saturday_noon = dt.datetime(2026, 12, 19, 12, 0, tzinfo=dt.UTC)
    assert job({"slot": saturday_noon}) == {"market_closed": 1}


def test_job_is_registered_under_its_name():
    from app.worker.jobs import REGISTRY

    assert option_marks_intraday.NAME in REGISTRY


def test_live_mark_uses_intraday_underlying_spot(monkeypatch):
    oc, inst, underlying, snap, today = _sample_objects(
        bid=Decimal("10.00"), ask=Decimal("10.40")
    )
    sess = _FakeSession(oc=oc, inst=inst, underlying=underlying, snap=snap)
    seen = {}

    def live(_session, underlying_id, day):
        seen["live"] = (underlying_id, day)
        return 260.0

    def daily_close(*_a):
        raise AssertionError("a live mark must not use the stale daily close")

    monkeypatch.setattr(option_marks, "_live_spot", live)
    monkeypatch.setattr(option_marks, "_underlying_spot", daily_close)
    monkeypatch.setattr(option_marks, "_rate_for", lambda *_: 0.04)

    res = option_marks.mark_option_from_snapshot(sess, 51)
    assert res is not None
    assert seen["live"] == (1, today)


def test_explicit_as_of_keeps_daily_close(monkeypatch):
    oc, inst, underlying, snap, today = _sample_objects(
        bid=Decimal("10.00"), ask=Decimal("10.40")
    )
    sess = _FakeSession(oc=oc, inst=inst, underlying=underlying, snap=snap)
    monkeypatch.setattr(option_marks, "_live_spot", lambda *_: pytest.fail("used"))
    monkeypatch.setattr(option_marks, "_underlying_spot", lambda *_: 245.0)
    monkeypatch.setattr(option_marks, "_rate_for", lambda *_: 0.04)

    assert option_marks.mark_option_from_snapshot(sess, 51, as_of=today) is not None
