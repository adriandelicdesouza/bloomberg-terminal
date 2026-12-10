"""holdings_check (#149): each rule, with the data helpers replaced (no database)."""

from __future__ import annotations

import datetime as dt

import pytest

from app.worker import holdings_check as hc

TODAY = dt.datetime.now(dt.UTC).date()


class FakeConn:
    def commit(self):
        pass


@pytest.fixture
def recorded(monkeypatch):
    events: list[dict] = []
    monkeypatch.setattr(
        hc,
        "record_event",
        lambda conn, ev, channels=(), env=None: events.append(ev.payload),
    )
    monkeypatch.setattr(hc, "_already_open", lambda conn, check, a, i: False)
    return events


def _setup(
    monkeypatch,
    *,
    close="100",
    mark_date=TODAY,
    qty="10",
    nav="1000",
    expiry=None,
    currency="USD",
):
    monkeypatch.setattr(
        hc, "_positions", lambda conn: [(1, 7, "ACME", "equity", currency, qty)]
    )
    monkeypatch.setattr(
        hc, "_latest", lambda conn, iid: None if close is None else (close, mark_date)
    )
    monkeypatch.setattr(hc, "_nav", lambda conn, a: nav)
    monkeypatch.setattr(hc, "_expiry", lambda conn, iid: expiry)


def _checks(events):
    return sorted(e["check"] for e in events)


def test_stale_mark_warns_when_the_close_is_old(monkeypatch, recorded) -> None:
    _setup(monkeypatch, mark_date=TODAY - dt.timedelta(days=10), nav="100000")
    hc.run_holding_checks(FakeConn(), env={"STALE_MARK_DAYS": "3"})
    assert "stale_mark" in _checks(recorded)


def test_fresh_mark_does_not_warn(monkeypatch, recorded) -> None:
    _setup(monkeypatch, mark_date=TODAY, nav="100000")
    hc.run_holding_checks(FakeConn(), env={})
    assert "stale_mark" not in _checks(recorded)


def test_concentration_warns_above_target(monkeypatch, recorded) -> None:
    # 10 x 100 = 1000 against NAV 2000 is 50%, above the 10% target.
    _setup(monkeypatch, close="100", qty="10", nav="2000", mark_date=TODAY)
    hc.run_holding_checks(FakeConn(), env={"CONCENTRATION_TARGET_PCT": "10"})
    assert "concentration" in _checks(recorded)


def test_concentration_within_target_does_not_warn(monkeypatch, recorded) -> None:
    _setup(monkeypatch, close="100", qty="1", nav="100000", mark_date=TODAY)
    hc.run_holding_checks(FakeConn(), env={"CONCENTRATION_TARGET_PCT": "10"})
    assert "concentration" not in _checks(recorded)


def test_option_expiring_soon_warns(monkeypatch, recorded) -> None:
    _setup(
        monkeypatch, mark_date=TODAY, nav="100000", expiry=TODAY + dt.timedelta(days=3)
    )
    hc.run_holding_checks(FakeConn(), env={"OPTION_EXPIRY_WARN_DAYS": "7"})
    assert "expiry" in _checks(recorded)


def test_option_far_from_expiry_does_not_warn(monkeypatch, recorded) -> None:
    _setup(
        monkeypatch, mark_date=TODAY, nav="100000", expiry=TODAY + dt.timedelta(days=60)
    )
    hc.run_holding_checks(FakeConn(), env={"OPTION_EXPIRY_WARN_DAYS": "7"})
    assert "expiry" not in _checks(recorded)


def test_no_close_is_unavailable_not_a_warning(monkeypatch, recorded) -> None:
    _setup(monkeypatch, close=None, nav="100000")
    counts = hc.run_holding_checks(FakeConn(), env={})
    assert recorded == [] and counts["unavailable"] >= 1


def test_non_usd_position_is_not_valued(monkeypatch, recorded) -> None:
    _setup(
        monkeypatch, close="100", qty="1000", nav="100", mark_date=TODAY, currency="CAD"
    )
    hc.run_holding_checks(FakeConn(), env={})
    assert "concentration" not in _checks(recorded)


def test_an_open_warning_is_not_repeated(monkeypatch, recorded) -> None:
    _setup(monkeypatch, close="100", qty="10", nav="2000", mark_date=TODAY)
    monkeypatch.setattr(hc, "_already_open", lambda conn, check, a, i: True)
    hc.run_holding_checks(FakeConn(), env={"CONCENTRATION_TARGET_PCT": "10"})
    assert recorded == []
