"""Tests for GET /api/instruments?sellable_in=<account>."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from types import SimpleNamespace

from app.api.routers import instruments as instruments_router


def test_list_instruments_sellable_in_returns_empty_for_unknown_account():
    class _Sess:
        def scalar(self, _stmt):
            return None

    out = instruments_router.list_instruments(_Sess(), sellable_in="NOPE")
    assert out == {"status": "ok", "items": []}


def test_list_instruments_sellable_in_filters_to_long_positions(monkeypatch):
    import portfolio.ledger as ledger_mod

    import app.api.db.pf_loader as pf_loader

    acct = SimpleNamespace(id=1, name="MAIN")
    inst_long = SimpleNamespace(
        id=10,
        kind="equity",
        display_symbol="NVDA",
        name="NVIDIA Corp",
        native_currency="USD",
        exchange_id=None,
        is_active=True,
        source="yahoo:yfinance",
        retrieved_at=dt.datetime(2026, 12, 13, tzinfo=dt.UTC),
    )

    class _Sess:
        def scalar(self, _stmt):
            return acct

        def scalars(self, _stmt):
            return SimpleNamespace(all=lambda: [inst_long])

    fake_ledger = SimpleNamespace(
        positions=[
            SimpleNamespace(instrument="10", direction="long", quantity=Decimal("5")),
            SimpleNamespace(instrument="20", direction="short", quantity=Decimal("3")),
        ]
    )

    monkeypatch.setattr(pf_loader, "load_events", lambda _s, _aid: [])
    monkeypatch.setattr(ledger_mod, "build_ledger", lambda _ev: fake_ledger)
    monkeypatch.setattr(instruments_router, "_strips", lambda _s, _ids: {})

    out = instruments_router.list_instruments(_Sess(), sellable_in="MAIN")
    assert len(out["items"]) == 1
    assert out["items"][0]["display_symbol"] == "NVDA"
    assert out["items"][0]["held_qty"] == "5"
