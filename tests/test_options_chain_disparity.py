"""Unit tests for options chain model Greeks, gap, and spot fallback (#676)."""

from __future__ import annotations

import datetime as dt
import math
from decimal import Decimal
from types import SimpleNamespace

import pytest
from options_platform.domain import OptionType
from options_platform.pricing.bsm import bsm_price

from app.api.routers import options as options_router

DAYS = 60
SPOT = 100.0
RATE_PAR = Decimal("4.08107742")  # ~4% continuous
SVI = {"a": 0.01, "b": 0.2, "rho": -0.4, "m": 0.0, "sigma": 0.2}


def _svi_vol(strike: float, forward: float, t: float) -> float:
    k = math.log(strike / forward)
    w = SVI["a"] + SVI["b"] * (
        SVI["rho"] * (k - SVI["m"]) + math.sqrt((k - SVI["m"]) ** 2 + SVI["sigma"] ** 2)
    )
    return math.sqrt(w / t)


class _FakeExecuteResult:
    def __init__(self, rows: list[tuple[object, object, str]]) -> None:
        self._rows = rows

    def all(self) -> list[tuple[object, object, str]]:
        return self._rows


class _FakeSession:
    def __init__(
        self,
        *,
        last_ts: dt.datetime,
        fitted: object | None,
        pairs: list[tuple[object, object, str]],
    ) -> None:
        self._scalars = [last_ts, fitted, len(pairs)]
        self._pairs = pairs

    def scalar(self, _stmt: object) -> object:
        return self._scalars.pop(0)

    def execute(self, _stmt: object) -> _FakeExecuteResult:
        return _FakeExecuteResult(self._pairs)


def _setup_chain_mocks(
    monkeypatch: pytest.MonkeyPatch,
    *,
    today: dt.date,
    now: dt.datetime,
    spot_row: object | None,
    surf: object | None,
    fitted: object | None,
    pairs: list[tuple[object, object, str]],
) -> _FakeSession:
    monkeypatch.setattr(
        options_router,
        "resolve_underlying",
        lambda _s, _id: SimpleNamespace(id=1),
    )
    monkeypatch.setattr(
        options_router.ondemand,
        "ensure",
        lambda _kind, _uid: SimpleNamespace(reason=None),
    )
    monkeypatch.setattr(
        options_router,
        "latest_close",
        lambda _s, _uid, _today: spot_row,
    )
    monkeypatch.setattr(
        options_router,
        "_rate_for",
        lambda _s, _days: (RATE_PAR, today - dt.timedelta(days=1), "UST_PAR"),
    )
    monkeypatch.setattr(
        options_router,
        "latest_surface_input",
        lambda _s, _uid, _exp: surf,
    )
    monkeypatch.setattr(
        options_router,
        "_band_sigma",
        lambda _s, _uid, _fit_slice, _t, _today: (0.25, "test_sigma"),
    )
    return _FakeSession(last_ts=now, fitted=fitted, pairs=pairs)


def test_wide_spread_quote_computes_model_greeks_and_gap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Wide-spread quote with fitted surface returns model, gap, and model Greeks."""
    today = dt.date.today()
    expiry = today + dt.timedelta(days=DAYS)
    now = dt.datetime.now(dt.UTC)
    t = DAYS / 365
    r_cont = math.log1p(float(RATE_PAR) / 100)
    forward = SPOT * math.exp(r_cont * t)

    spot_row = SimpleNamespace(
        close=Decimal("100.00"),
        source="test_close",
        trade_date=today - dt.timedelta(days=1),
    )
    surf = SimpleNamespace(
        forward=Decimal(f"{forward:.6f}"),
        source="test_surf_in",
        retrieved_at=now,
    )
    fitted = SimpleNamespace(
        model="svi",
        source="test_svi",
        as_of_ts=now,
        params={
            "slices": [{"expiry_years": t, "params": dict(SVI), "forward": forward}]
        },
    )
    # Wide quote: bid=1.00, ask=2.00 -> mid=1.50, spread/mid=66.7% > 25% (D34 reject)
    snap = SimpleNamespace(
        bid=Decimal("1.00"), ask=Decimal("2.00"), source="test_chain"
    )
    contract = SimpleNamespace(
        instrument_id=101,
        strike=Decimal("100"),
        right="C",
        style="European",
    )
    session = _setup_chain_mocks(
        monkeypatch,
        today=today,
        now=now,
        spot_row=spot_row,
        surf=surf,
        fitted=fitted,
        pairs=[(snap, contract, "TEST270122C00100000")],
    )

    body = options_router.chain(
        id="TEST",
        session=session,  # type: ignore[arg-type]
        expiry=expiry,
        side="calls",
        model="bs",
        band="all",
    )

    assert body["status"] == "ok"
    assert len(body["rows"]) == 1
    row = body["rows"][0]
    assert row["occ_symbol"] == "TEST270122C00100000"
    assert row["quote_status"]["value"].startswith("rejected:")
    assert row["iv"]["status"] == "unavailable"
    assert row["model"]["status"] == "ok"
    assert row["gap"]["status"] == "ok"
    assert row["gap"]["source"] == "derived: mid minus model (wide quote)"
    expected_gap = Decimal("1.50") - Decimal(row["model"]["value"])
    assert Decimal(row["gap"]["value"]) == pytest.approx(
        expected_gap, abs=Decimal("1e-6")
    )
    for greek in ("delta", "gamma", "theta", "vega"):
        assert row[greek]["status"] == "ok", row[greek]
        assert "model BSM" in row[greek]["source"]


def test_wide_spread_quote_american_crr_computes_model_greeks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Wide-spread American option with model='crr' computes CRR model Greeks."""
    today = dt.date.today()
    expiry = today + dt.timedelta(days=DAYS)
    now = dt.datetime.now(dt.UTC)
    t = DAYS / 365
    r_cont = math.log1p(float(RATE_PAR) / 100)
    forward = SPOT * math.exp(r_cont * t)

    spot_row = SimpleNamespace(
        close=Decimal("100.00"),
        source="test_close",
        trade_date=today - dt.timedelta(days=1),
    )
    surf = SimpleNamespace(
        forward=Decimal(f"{forward:.6f}"),
        source="test_surf_in",
        retrieved_at=now,
    )
    fitted = SimpleNamespace(
        model="svi",
        source="test_svi",
        as_of_ts=now,
        params={
            "slices": [{"expiry_years": t, "params": dict(SVI), "forward": forward}]
        },
    )
    snap = SimpleNamespace(
        bid=Decimal("1.00"), ask=Decimal("2.00"), source="test_chain"
    )
    contract = SimpleNamespace(
        instrument_id=102,
        strike=Decimal("100"),
        right="C",
        style="American",
    )
    session = _setup_chain_mocks(
        monkeypatch,
        today=today,
        now=now,
        spot_row=spot_row,
        surf=surf,
        fitted=fitted,
        pairs=[(snap, contract, "TEST270122C00100000")],
    )

    body = options_router.chain(
        id="TEST",
        session=session,  # type: ignore[arg-type]
        expiry=expiry,
        side="calls",
        model="crr",
        band="all",
    )

    assert body["status"] == "ok"
    row = body["rows"][0]
    assert row["model"]["status"] == "ok"
    assert row["gap"]["status"] == "ok"
    assert row["gap"]["source"] == "derived: mid minus model (wide quote)"
    for greek in ("delta", "gamma", "theta", "vega"):
        assert row[greek]["status"] == "ok", row[greek]
        assert "model CRR" in row[greek]["source"]


def test_missing_surface_input_falls_back_to_price_daily_spot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing VolSurfaceInput falls back to PriceDaily spot for IV/Greeks/Model."""
    today = dt.date.today()
    expiry = today + dt.timedelta(days=DAYS)
    now = dt.datetime.now(dt.UTC)
    t = DAYS / 365
    r_cont = math.log1p(float(RATE_PAR) / 100)
    forward = SPOT * math.exp(r_cont * t)
    vol = _svi_vol(100.0, forward, t)
    fair_px = bsm_price(SPOT, 100.0, t, r_cont, vol, OptionType.CALL, 0.0)
    mid = Decimal(f"{fair_px:.6f}")

    spot_row = SimpleNamespace(
        close=Decimal("100.00"),
        source="test_close",
        trade_date=today - dt.timedelta(days=1),
    )
    fitted = SimpleNamespace(
        model="svi",
        source="test_svi",
        as_of_ts=now,
        params={
            "slices": [{"expiry_years": t, "params": dict(SVI), "forward": forward}]
        },
    )
    snap = SimpleNamespace(
        bid=mid - Decimal("0.02"),
        ask=mid + Decimal("0.02"),
        source="test_chain",
    )
    contract = SimpleNamespace(
        instrument_id=103,
        strike=Decimal("100"),
        right="C",
        style="European",
    )
    session = _setup_chain_mocks(
        monkeypatch,
        today=today,
        now=now,
        spot_row=spot_row,
        surf=None,
        fitted=fitted,
        pairs=[(snap, contract, "TEST270122C00100000")],
    )

    body = options_router.chain(
        id="TEST",
        session=session,  # type: ignore[arg-type]
        expiry=expiry,
        side="calls",
        model="bs",
        band="all",
    )

    assert body["status"] == "ok"
    inputs = {i["label"]: i["value"] for i in body["inputs"]}
    assert inputs["Spot (stored close)"]["status"] == "ok"
    assert inputs["Forward (parity)"]["status"] == "unavailable"

    row = body["rows"][0]
    assert row["iv"]["status"] == "ok"
    assert float(row["iv"]["value"]) == pytest.approx(vol, abs=1e-4)
    assert row["model"]["status"] == "ok"
    assert row["gap"]["status"] == "ok"
    assert float(row["gap"]["value"]) == pytest.approx(0.0, abs=1e-4)
    for greek in ("delta", "gamma", "theta", "vega"):
        assert row[greek]["status"] == "ok", row[greek]


def test_chain_summary_includes_arbitrage_flags(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Chain summary includes Parity/Vertical flags and exposes arbitrage list."""
    today = dt.date.today()
    expiry = today + dt.timedelta(days=DAYS)
    now = dt.datetime.now(dt.UTC)
    t = DAYS / 365
    r_cont = math.log1p(float(RATE_PAR) / 100)
    forward = SPOT * math.exp(r_cont * t)

    spot_row = SimpleNamespace(
        close=Decimal("100.00"),
        source="test_close",
        trade_date=today - dt.timedelta(days=1),
    )
    surf = SimpleNamespace(
        forward=Decimal(f"{forward:.6f}"),
        source="test_surf_in",
        retrieved_at=now,
    )
    fitted = SimpleNamespace(
        model="svi",
        source="test_svi",
        as_of_ts=now,
        params={
            "slices": [{"expiry_years": t, "params": dict(SVI), "forward": forward}]
        },
    )
    # Build quotes at K=95 and K=100 with a call vertical inversion (C(100) > C(95))
    # and a put-call parity violation at K=100.
    pairs = [
        (
            SimpleNamespace(
                bid=Decimal("4.95"), ask=Decimal("5.05"), source="test_chain"
            ),
            SimpleNamespace(
                instrument_id=201, strike=Decimal("95"), right="C", style="European"
            ),
            "TEST270122C00095000",
        ),
        (
            SimpleNamespace(
                bid=Decimal("5.45"), ask=Decimal("5.55"), source="test_chain"
            ),
            SimpleNamespace(
                instrument_id=202, strike=Decimal("100"), right="C", style="European"
            ),
            "TEST270122C00100000",
        ),
        (
            SimpleNamespace(
                bid=Decimal("2.95"), ask=Decimal("3.05"), source="test_chain"
            ),
            SimpleNamespace(
                instrument_id=203, strike=Decimal("100"), right="P", style="European"
            ),
            "TEST270122P00100000",
        ),
    ]
    session = _setup_chain_mocks(
        monkeypatch,
        today=today,
        now=now,
        spot_row=spot_row,
        surf=surf,
        fitted=fitted,
        pairs=pairs,
    )

    body = options_router.chain(
        id="TEST",
        session=session,  # type: ignore[arg-type]
        expiry=expiry,
        side="both",
        model="bs",
        band="all",
    )

    assert body["status"] == "ok"
    summary = {row["label"]: row["value"] for row in body["summary"]}
    assert summary["Parity flags"]["status"] == "ok"
    assert summary["Parity flags"]["value"] == "1"
    assert summary["Parity flags"]["source"] == "derived from chain mids"
    assert summary["Vertical flags"]["status"] == "ok"
    assert summary["Vertical flags"]["value"] == "1"
    assert summary["Vertical flags"]["source"] == "derived from chain mids"

    types = {item["type"] for item in body["arbitrage"]}
    assert types == {"put_call_parity", "vertical_monotonicity"}
