"""Tests for option mark computation, storage, and portfolio valuation (D10)."""

from __future__ import annotations

import datetime as dt
import os
from decimal import Decimal
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from app.api import option_marks
from app.api.db.models_ref import Instrument, OptionContract
from app.api.routers import pf as pf_router

TZ = ZoneInfo("America/Toronto")
DB_URL = os.environ.get("PF_TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not DB_URL, reason="set PF_TEST_DATABASE_URL")


class _FakeSession:
    def __init__(self, *, oc, inst, underlying, snap, spot=150.0):
        self._oc = oc
        self._inst = inst
        self._underlying = underlying
        self._snap = snap
        self._spot = spot

    def get(self, model, pk):
        if model is OptionContract and pk == self._oc.instrument_id:
            return self._oc
        if model is Instrument:
            if pk == self._inst.id:
                return self._inst
            if pk == self._underlying.id:
                return self._underlying
        return None

    def scalar(self, _stmt):
        return self._snap


def _sample_objects(*, bid, ask, iv=Decimal("0.35"), style="American"):
    today = dt.datetime.now(TZ).date()
    expiry = today + dt.timedelta(days=40)
    snap_ts = dt.datetime.combine(today, dt.time(16, 0), tzinfo=TZ)
    underlying = SimpleNamespace(id=1, display_symbol="NVDA", native_currency="USD")
    inst = SimpleNamespace(
        id=51,
        kind="option",
        display_symbol="NVDA270122C00250000",
        native_currency="USD",
    )
    oc = SimpleNamespace(
        instrument_id=51,
        underlying_instrument_id=1,
        right="C",
        strike=Decimal("250"),
        expiry=expiry,
        style=style,
        multiplier=100,
    )
    snap = SimpleNamespace(
        contract_id=51,
        underlying_id=1,
        snapshot_ts=snap_ts,
        bid=bid,
        ask=ask,
        last=Decimal("10.00"),
        iv_vendor=iv,
        currency="USD",
        source="yfinance",
        retrieved_at=snap_ts,
    )
    return oc, inst, underlying, snap, today


def test_mark_option_accepts_tight_two_sided_quote(monkeypatch):
    oc, inst, underlying, snap, today = _sample_objects(
        bid=Decimal("10.00"), ask=Decimal("10.40")
    )
    sess = _FakeSession(oc=oc, inst=inst, underlying=underlying, snap=snap)
    monkeypatch.setattr(option_marks, "_underlying_spot", lambda *_: 245.0)
    monkeypatch.setattr(option_marks, "_rate_for", lambda *_: 0.04)

    res = option_marks.mark_option_from_snapshot(sess, 51, as_of=today)
    assert res is not None
    assert res.method == "quote"
    assert res.value == Decimal("10.20")
    assert res.quote_acceptance == "accepted"


def test_mark_option_falls_back_to_crr_on_wide_spread(monkeypatch):
    oc, inst, underlying, snap, today = _sample_objects(
        bid=Decimal("5.00"), ask=Decimal("15.00"), iv=Decimal("0.40")
    )
    sess = _FakeSession(oc=oc, inst=inst, underlying=underlying, snap=snap)
    monkeypatch.setattr(option_marks, "_underlying_spot", lambda *_: 245.0)
    monkeypatch.setattr(option_marks, "_rate_for", lambda *_: 0.04)

    res = option_marks.mark_option_from_snapshot(sess, 51, as_of=today)
    assert res is not None
    assert res.method == "model_crr"
    assert res.value > 0
    assert res.model_inputs_hash is not None
    assert res.quote_acceptance is not None
    assert res.quote_acceptance.startswith("rejected:")


def test_mark_option_handles_crossed_market_without_raising(monkeypatch):
    oc, inst, underlying, snap, today = _sample_objects(
        bid=Decimal("12.00"), ask=Decimal("10.00"), iv=Decimal("0.40")
    )
    sess = _FakeSession(oc=oc, inst=inst, underlying=underlying, snap=snap)
    monkeypatch.setattr(option_marks, "_underlying_spot", lambda *_: 245.0)
    monkeypatch.setattr(option_marks, "_rate_for", lambda *_: 0.04)

    res = option_marks.mark_option_from_snapshot(sess, 51, as_of=today)
    assert res is not None
    assert res.method == "model_crr"
    assert res.quote_acceptance == "rejected: crossed market"


def test_mark_option_returns_none_when_expired(monkeypatch):
    oc, inst, underlying, snap, today = _sample_objects(
        bid=Decimal("10.00"), ask=Decimal("10.40")
    )
    oc.expiry = today - dt.timedelta(days=1)
    sess = _FakeSession(oc=oc, inst=inst, underlying=underlying, snap=snap)
    monkeypatch.setattr(option_marks, "_underlying_spot", lambda *_: 245.0)

    assert option_marks.mark_option_from_snapshot(sess, 51, as_of=today) is None


def test_mark_option_returns_none_when_no_snapshot(monkeypatch):
    oc, inst, underlying, _, today = _sample_objects(
        bid=Decimal("10.00"), ask=Decimal("10.40")
    )
    sess = _FakeSession(oc=oc, inst=inst, underlying=underlying, snap=None)
    assert option_marks.mark_option_from_snapshot(sess, 51, as_of=today) is None


def test_pf_overview_applies_option_multiplier_and_snapshot_fallback(monkeypatch):
    today = dt.datetime.now(TZ).date()
    fake_acct = SimpleNamespace(id=1, name="MAIN")
    fake_pos = SimpleNamespace(
        instrument="51",
        direction="long",
        quantity=Decimal("2"),
        currency="USD",
        cost_basis=Decimal("2000.00"),
        cost_basis_usd=Decimal("2000.00"),
        avg_cost=Decimal("10.00"),
        avg_cost_usd=Decimal("10.00"),
    )
    fake_ledger = SimpleNamespace(
        positions=[fake_pos],
        realized_usd=Decimal("0"),
        realized_native={"USD": Decimal("0")},
    )
    fake_mark = option_marks.OptionMarkResult(
        instrument_id=51,
        mark_date=today,
        value=Decimal("12.50"),
        currency="USD",
        method="quote",
        quote_acceptance="accepted",
        model_inputs_hash=None,
        source="yfinance chain quote",
        retrieved_at=dt.datetime.now(dt.UTC),
    )

    class _OverviewSession:
        def scalar(self, _stmt):
            return fake_acct

        def scalars(self, _stmt):
            return SimpleNamespace(all=lambda: [])

    monkeypatch.setattr(pf_router, "load_events", lambda _s, _aid: [])
    monkeypatch.setattr(pf_router, "build_ledger", lambda _ev: fake_ledger)
    monkeypatch.setattr(
        pf_router, "instrument_terms", lambda _s, _ids: {51: ("option", Decimal("100"))}
    )
    monkeypatch.setattr(
        pf_router, "mark_option_from_snapshot", lambda _s, _iid: fake_mark
    )

    out = pf_router.overview(_OverviewSession(), "MAIN")
    assert out["status"] == "ok"
    pos = out["positions"][0]
    assert pos["mark"]["status"] == "ok"
    assert pos["mark"]["value"] == "12.50"
    # 2 contracts * $12.50 * 100 multiplier = $2,500.00
    assert Decimal(pos["market_value_usd"]) == Decimal("2500.00")
    assert Decimal(pos["unrealized_usd"]) == Decimal("500.00")


def test_mark_option_ignores_zeroed_iv_on_rejected_quote(monkeypatch):
    # Dead chain: zero bid/ask and vendor IV 0.00001. That IV must not price the mark.
    oc, inst, underlying, snap, today = _sample_objects(
        bid=Decimal("0"), ask=Decimal("0"), iv=Decimal("0.00001")
    )
    sess = _FakeSession(oc=oc, inst=inst, underlying=underlying, snap=snap)
    monkeypatch.setattr(option_marks, "_underlying_spot", lambda *_: 245.0)
    monkeypatch.setattr(option_marks, "_rate_for", lambda *_: 0.04)

    res = option_marks.mark_option_from_snapshot(sess, 51, as_of=today)
    assert res is None
