"""DB-free unit tests for on-demand option surface fitting (#679)."""

from __future__ import annotations

import datetime as dt
import math
from decimal import Decimal
from types import SimpleNamespace

import pytest
from options_platform.domain import OptionType
from options_platform.pricing.bsm import bsm_price

from app.api import option_surface


class _FakeResult:
    def __init__(self, rows: list[object]) -> None:
        self._rows = rows

    def all(self) -> list[object]:
        return self._rows


class _FakeSession:
    def __init__(
        self,
        *,
        scalars: list[object] | None = None,
        executes: list[list[object]] | None = None,
        instrument: object | None = None,
    ) -> None:
        self._scalars = list(scalars or [])
        self._executes = [list(r) for r in (executes or [])]
        self._instrument = instrument
        self.scalar_calls = 0
        self.committed = 0
        self.rolled_back = 0

    def scalar(self, _stmt: object) -> object:
        self.scalar_calls += 1
        return self._scalars.pop(0)

    def get(self, _model: object, _pk: object) -> object | None:
        return self._instrument

    def execute(self, _stmt: object) -> _FakeResult:
        return _FakeResult(self._executes.pop(0))

    def commit(self) -> None:
        self.committed += 1

    def rollback(self) -> None:
        self.rolled_back += 1


def _synthetic_snap_rows(
    day: dt.date,
    expiry: dt.date,
    ts: dt.datetime,
    *,
    spot: float = 100.0,
    rate_pct: float = 4.0,
    vol: float = 0.25,
    strikes: list[int] | None = None,
) -> list[tuple[object, object]]:
    years = (expiry - day).days / 365
    r = math.log1p(rate_pct / 100)
    rows: list[tuple[object, object]] = []
    for k in strikes or [85, 90, 95, 100, 105, 110, 115]:
        for right, kind in (("C", OptionType.CALL), ("P", OptionType.PUT)):
            px = Decimal(str(round(bsm_price(spot, k, years, r, vol, kind, 0.01), 4)))
            snap = SimpleNamespace(
                source="yfinance",
                bid=px - Decimal("0.02"),
                ask=px + Decimal("0.02"),
                last=px,
                volume=10,
                open_interest=50,
                iv_vendor=Decimal("0.25"),
                last_trade_time=None,
                retrieved_at=ts,
            )
            contract = SimpleNamespace(
                expiry=expiry,
                strike=Decimal(k),
                right=right,
            )
            rows.append((snap, contract))
    return rows


@pytest.fixture(autouse=True)
def _clear_cooldown() -> None:
    option_surface._failed.clear()


def test_ensure_surface_fits_and_commits(monkeypatch: pytest.MonkeyPatch) -> None:
    """Synthetic snapshots fit via chains.fit_expiry and chains.build_surface."""
    today = dt.date(2026, 12, 14)
    expiry = today + dt.timedelta(days=45)
    ts = dt.datetime(2026, 12, 14, 21, 0, tzinfo=dt.UTC)
    snap_rows = _synthetic_snap_rows(today, expiry, ts)
    curve_rows = [(1, Decimal("4.0")), (3, Decimal("4.0")), (6, Decimal("4.0"))]
    session = _FakeSession(
        scalars=[ts, None, today],
        executes=[curve_rows, snap_rows],
        instrument=SimpleNamespace(id=7, display_symbol="AAPL"),
    )

    monkeypatch.setattr(
        option_surface.chains,
        "latest_close",
        lambda _s, _uid, _day: (100.0, today),
    )
    built: list[tuple[int, dt.date, dt.datetime, int, float, str, str]] = []

    def _fake_build(
        _session: object,
        underlying_id: int,
        day: dt.date,
        as_of_ts: dt.datetime,
        fits: list[object],
        spot: float,
        source: str,
        _flags: list[object],
        symbol: str,
    ) -> None:
        built.append((underlying_id, day, as_of_ts, len(fits), spot, source, symbol))

    monkeypatch.setattr(option_surface.chains, "build_surface", _fake_build)

    ok = option_surface.ensure_surface_for_underlying(
        session,  # type: ignore[arg-type]
        7,
        as_of=today,
    )

    assert ok is True
    assert session.committed == 1
    assert session.rolled_back == 0
    assert built == [(7, today, ts, 1, 100.0, "yfinance", "AAPL")]


def test_ensure_surface_skips_when_already_exists() -> None:
    """Existing VolSurface at latest snapshot_ts returns False without refitting."""
    ts = dt.datetime(2026, 12, 14, 21, 0, tzinfo=dt.UTC)
    session = _FakeSession(scalars=[ts, 99])

    ok = option_surface.ensure_surface_for_underlying(
        session,  # type: ignore[arg-type]
        7,
    )

    assert ok is False
    assert session.committed == 0
    assert 7 not in option_surface._failed


def test_ensure_surface_missing_spot_records_cooldown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing PriceDaily close returns False and sets cooldown for underlying."""
    today = dt.date(2026, 12, 14)
    ts = dt.datetime(2026, 12, 14, 21, 0, tzinfo=dt.UTC)
    session = _FakeSession(
        scalars=[ts, None],
        instrument=SimpleNamespace(id=11, display_symbol="MSFT"),
    )
    monkeypatch.setattr(
        option_surface.chains, "latest_close", lambda _s, _uid, _day: None
    )

    assert (
        option_surface.ensure_surface_for_underlying(
            session,  # type: ignore[arg-type]
            11,
            as_of=today,
        )
        is False
    )
    assert 11 in option_surface._failed

    # Second call within cooldown returns False immediately without querying DB.
    session2 = _FakeSession()
    assert (
        option_surface.ensure_surface_for_underlying(
            session2,  # type: ignore[arg-type]
            11,
            as_of=today,
        )
        is False
    )
    assert session2.scalar_calls == 0


def test_ensure_surface_missing_curve_returns_false(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing UST_PAR YieldCurve returns False gracefully and sets cooldown."""
    today = dt.date(2026, 12, 14)
    ts = dt.datetime(2026, 12, 14, 21, 0, tzinfo=dt.UTC)
    session = _FakeSession(
        scalars=[ts, None, None],
        instrument=SimpleNamespace(id=12, display_symbol="NVDA"),
    )
    monkeypatch.setattr(
        option_surface.chains,
        "latest_close",
        lambda _s, _uid, _day: (130.0, today),
    )

    assert (
        option_surface.ensure_surface_for_underlying(
            session,  # type: ignore[arg-type]
            12,
            as_of=today,
        )
        is False
    )
    assert 12 in option_surface._failed
    assert session.committed == 0


def test_ensure_surface_too_few_strikes_returns_false(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Too few strikes to fit any expiry returns False and records cooldown."""
    today = dt.date(2026, 12, 14)
    expiry = today + dt.timedelta(days=45)
    ts = dt.datetime(2026, 12, 14, 21, 0, tzinfo=dt.UTC)
    snap_rows = _synthetic_snap_rows(today, expiry, ts, strikes=[95, 100, 105])
    curve_rows = [(1, Decimal("4.0")), (3, Decimal("4.0"))]
    session = _FakeSession(
        scalars=[ts, None, today],
        executes=[curve_rows, snap_rows],
        instrument=SimpleNamespace(id=13, display_symbol="AMD"),
    )
    monkeypatch.setattr(
        option_surface.chains,
        "latest_close",
        lambda _s, _uid, _day: (100.0, today),
    )

    assert (
        option_surface.ensure_surface_for_underlying(
            session,  # type: ignore[arg-type]
            13,
            as_of=today,
        )
        is False
    )
    assert 13 in option_surface._failed
    assert session.committed == 0


def test_ensure_surface_exception_rolls_back_and_sets_cooldown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unexpected errors roll back the session, set cooldown, and never raise."""
    today = dt.date(2026, 12, 14)
    expiry = today + dt.timedelta(days=45)
    ts = dt.datetime(2026, 12, 14, 21, 0, tzinfo=dt.UTC)
    snap_rows = _synthetic_snap_rows(today, expiry, ts)
    curve_rows = [(1, Decimal("4.0")), (3, Decimal("4.0"))]
    session = _FakeSession(
        scalars=[ts, None, today],
        executes=[curve_rows, snap_rows],
        instrument=SimpleNamespace(id=14, display_symbol="TSLA"),
    )
    monkeypatch.setattr(
        option_surface.chains,
        "latest_close",
        lambda _s, _uid, _day: (100.0, today),
    )

    def _boom(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("db write failed")

    monkeypatch.setattr(option_surface.chains, "build_surface", _boom)

    assert (
        option_surface.ensure_surface_for_underlying(
            session,  # type: ignore[arg-type]
            14,
            as_of=today,
        )
        is False
    )
    assert session.rolled_back == 1
    assert session.committed == 0
    assert 14 in option_surface._failed
