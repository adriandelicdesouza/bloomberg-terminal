"""Unit tests for cross-expiry and cross-underlying options disparity scanner (#677)."""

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


class _FakeScalarsResult:
    def __init__(self, rows: list[object]) -> None:
        self._rows = rows

    def all(self) -> list[object]:
        return self._rows


class _FakeSession:
    def __init__(
        self,
        *,
        scalars_seq: list[object],
        execute_rows: list[list[tuple[object, object, str]]],
        underlyings: list[object] | None = None,
    ) -> None:
        self._scalars_seq = list(scalars_seq)
        self._execute_rows = list(execute_rows)
        self._underlyings = underlyings or []

    def scalar(self, _stmt: object) -> object:
        return self._scalars_seq.pop(0)

    def scalars(self, _stmt: object) -> _FakeScalarsResult:
        return _FakeScalarsResult(self._underlyings)

    def execute(self, _stmt: object) -> _FakeExecuteResult:
        return _FakeExecuteResult(self._execute_rows.pop(0))


def _make_contract(
    cid: int, strike: str, right: str, expiry: dt.date, occ: str
) -> SimpleNamespace:
    return SimpleNamespace(
        instrument_id=cid,
        strike=Decimal(strike),
        right=right,
        expiry=expiry,
        style="European",
        occ_symbol=occ,
    )


def test_disparities_cheap_rich_actionable_and_sorting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ranks actionable contracts first, then by |gap| desc; classifies CHEAP/RICH."""
    today = dt.date.today()
    expiry = today + dt.timedelta(days=DAYS)
    now = dt.datetime.now(dt.UTC)
    t = DAYS / 365
    r_cont = math.log1p(float(RATE_PAR) / 100)
    forward = SPOT * math.exp(r_cont * t)
    vol = _svi_vol(100.0, forward, t)
    fair = Decimal(
        f"{bsm_price(SPOT, 100.0, t, r_cont, vol, OptionType.CALL, 0.0):.4f}"
    )

    spot_row = SimpleNamespace(
        close=Decimal("100.00"),
        source="test_close",
        trade_date=today - dt.timedelta(days=1),
    )
    surf = SimpleNamespace(
        forward=Decimal(f"{forward:.6f}"),
        source="test_surf",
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

    # 1) CHEAP & actionable: ask < fair (small gap = -0.30)
    c1 = _make_contract(101, "100", "C", expiry, "TEST260101C00100000")
    s1 = SimpleNamespace(
        bid=fair - Decimal("0.50"), ask=fair - Decimal("0.10"), source="test_chain"
    )
    # 2) CHEAP & NOT actionable: mid < fair, but ask > fair (large gap = -0.80)
    c2 = _make_contract(102, "100", "C", expiry, "TEST260101C00100001")
    s2 = SimpleNamespace(
        bid=fair - Decimal("2.00"), ask=fair + Decimal("0.40"), source="test_chain"
    )
    # 3) RICH & actionable: bid > fair (larger gap = +0.60 than c1's 0.30)
    c3 = _make_contract(103, "100", "C", expiry, "TEST260101C00100002")
    s3 = SimpleNamespace(
        bid=fair + Decimal("0.40"), ask=fair + Decimal("0.80"), source="test_chain"
    )
    # 4) RICH & NOT actionable: mid > fair, but bid < fair (gap = +0.20)
    c4 = _make_contract(104, "100", "C", expiry, "TEST260101C00100003")
    s4 = SimpleNamespace(
        bid=fair - Decimal("0.20"), ask=fair + Decimal("0.60"), source="test_chain"
    )

    monkeypatch.setattr(
        options_router,
        "resolve_underlying",
        lambda _s, _id: SimpleNamespace(id=1, display_symbol="TEST"),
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

    session = _FakeSession(
        scalars_seq=[now, fitted],
        execute_rows=[
            [
                (s1, c1, c1.occ_symbol),
                (s2, c2, c2.occ_symbol),
                (s3, c3, c3.occ_symbol),
                (s4, c4, c4.occ_symbol),
            ]
        ],
    )

    body = options_router.underlying_disparities(
        id="TEST",
        session=session,  # type: ignore[arg-type]
        model="bs",
    )

    assert body["status"] == "ok"
    rows = body["rows"]
    assert [r["contract_id"] for r in rows] == [103, 101, 102, 104]

    by_id = {r["contract_id"]: r for r in rows}
    assert by_id[103]["signal"]["value"] == "RICH"
    assert by_id[103]["actionable"] is True
    assert by_id[101]["signal"]["value"] == "CHEAP"
    assert by_id[101]["actionable"] is True
    assert by_id[102]["signal"]["value"] == "CHEAP"
    assert by_id[102]["actionable"] is False
    assert by_id[104]["signal"]["value"] == "RICH"
    assert by_id[104]["actionable"] is False

    # edge_over_spread = |gap| / half_spread for c1: 0.30 / 0.20 = 1.5
    assert Decimal(by_id[101]["edge_over_spread"]["value"]) == pytest.approx(
        Decimal("1.5"), abs=Decimal("0.01")
    )
    assert Decimal(by_id[101]["gap_pct"]["value"]) < 0
    assert by_id[101]["label"] == f"100C {expiry.strftime('%m/%d')}"


def test_cross_underlying_disparities_merges_and_limits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GET /disparities scans active equities/ETFs, merges, sorts, and applies limit."""
    today = dt.date.today()
    expiry = today + dt.timedelta(days=DAYS)
    now = dt.datetime.now(dt.UTC)
    t = DAYS / 365
    r_cont = math.log1p(float(RATE_PAR) / 100)
    forward = SPOT * math.exp(r_cont * t)
    vol = _svi_vol(100.0, forward, t)
    fair = Decimal(
        f"{bsm_price(SPOT, 100.0, t, r_cont, vol, OptionType.CALL, 0.0):.4f}"
    )

    spot_row = SimpleNamespace(
        close=Decimal("100.00"),
        source="test_close",
        trade_date=today - dt.timedelta(days=1),
    )
    surf = SimpleNamespace(
        forward=Decimal(f"{forward:.6f}"),
        source="test_surf",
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

    u1 = SimpleNamespace(id=1, display_symbol="AAA")
    u2 = SimpleNamespace(id=2, display_symbol="BBB")

    c1 = _make_contract(201, "100", "C", expiry, "AAA260101C00100000")
    s1 = SimpleNamespace(
        bid=fair - Decimal("0.50"), ask=fair - Decimal("0.10"), source="test_chain"
    )
    c2 = _make_contract(202, "100", "C", expiry, "BBB260101C00100000")
    s2 = SimpleNamespace(
        bid=fair + Decimal("0.30"), ask=fair + Decimal("0.70"), source="test_chain"
    )

    monkeypatch.setattr(options_router, "latest_close", lambda _s, _uid, _t: spot_row)
    monkeypatch.setattr(
        options_router,
        "_rate_for",
        lambda _s, _days: (RATE_PAR, today - dt.timedelta(days=1), "UST_PAR"),
    )
    monkeypatch.setattr(
        options_router, "latest_surface_input", lambda _s, _uid, _exp: surf
    )

    session = _FakeSession(
        scalars_seq=[now, fitted, now, fitted],
        execute_rows=[[(s1, c1, c1.occ_symbol)], [(s2, c2, c2.occ_symbol)]],
        underlyings=[u1, u2],
    )

    body = options_router.disparities(
        session=session,  # type: ignore[arg-type]
        limit=1,
        model="bs",
    )
    assert body["status"] == "ok"
    assert len(body["rows"]) == 1
    assert body["rows"][0]["symbol"] == "BBB"
    assert body["rows"][0]["contract_id"] == 202


def test_disparities_route_registered_before_id_routes() -> None:
    """Static /api/options/disparities route is registered before /{id}/... routes."""
    paths = [
        getattr(r, "path", "")
        for r in options_router.router.routes
        if hasattr(r, "path")
    ]
    assert "/api/options/disparities" in paths
    assert "/api/options/{id}/disparities" in paths
    assert paths.index("/api/options/disparities") < paths.index(
        "/api/options/{id}/expiries"
    )
