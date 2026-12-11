"""Fixtures for the options and surface route tests (#214, #215).

Route tests need a disposable Postgres 17 database in PF_TEST_DATABASE_URL. The
fixture drops and recreates the schema, as tests/test_platform_api.py does.
Each test uses its own ticker, so tests do not see each other's rows.
"""

from __future__ import annotations

import datetime as dt
import os
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.api.db.models_market import (
    OptionChainSnapshot,
    PriceDaily,
    VolGridDaily,
    VolMetricsDaily,
    VolSurface,
    VolSurfaceInput,
    YieldCurve,
)
from app.api.db.models_ref import Currency, Instrument, OptionContract
from app.api.main import create_app

DB_URL = os.environ.get("PF_TEST_DATABASE_URL")
ROOT = Path(__file__).resolve().parents[2]
LAN = ("192.168.2.40", 50000)

needs_db = pytest.mark.skipif(
    not DB_URL, reason="set PF_TEST_DATABASE_URL to a disposable Postgres 17 database"
)


def reset_and_migrate(url: str) -> None:
    from alembic import command
    from alembic.config import Config

    eng = create_engine(url)
    with eng.begin() as conn:
        names = (
            conn.execute(
                text(
                    "SELECT nspname FROM pg_namespace WHERE nspname NOT LIKE 'pg\\_%' "
                    "AND nspname <> 'information_schema'"
                )
            )
            .scalars()
            .all()
        )
        for name in names:
            conn.execute(text(f'DROP SCHEMA "{name}" CASCADE'))
        conn.execute(text("CREATE SCHEMA public"))
    eng.dispose()
    os.environ["DATABASE_URL"] = url
    command.upgrade(Config(str(ROOT / "app" / "migrations" / "alembic.ini")), "head")


@pytest.fixture(scope="module")
def session_factory():
    if not DB_URL:
        pytest.skip("set PF_TEST_DATABASE_URL to a disposable Postgres 17 database")
    reset_and_migrate(DB_URL)
    eng = create_engine(DB_URL)
    factory = sessionmaker(bind=eng, expire_on_commit=False)
    with factory() as s:
        s.merge(Currency(code="USD", name="US Dollar", minor_units=2, source="test"))
        s.commit()
    yield factory
    eng.dispose()
    reset_and_migrate(DB_URL)


@pytest.fixture
def client(session_factory):
    return TestClient(create_app(session_factory=session_factory), client=LAN)


# ---- seeding helpers (each takes an open session and does not commit) ----


def add_stock(s, symbol: str) -> Instrument:
    inst = Instrument(
        kind="equity",
        display_symbol=symbol,
        name=f"{symbol} test",
        native_currency="USD",
        source="test",
    )
    s.add(inst)
    s.flush()
    return inst


def add_contract(
    s,
    underlying: Instrument,
    strike: str,
    right: str,
    expiry: dt.date,
    style: str = "European",
) -> OptionContract:
    opt = Instrument(
        kind="option",
        display_symbol=f"{underlying.display_symbol}{expiry:%y%m%d}{right}{strike}",
        name="option test",
        native_currency="USD",
        source="test",
    )
    s.add(opt)
    s.flush()
    contract = OptionContract(
        instrument_id=opt.id,
        underlying_instrument_id=underlying.id,
        right=right,
        strike=Decimal(strike),
        expiry=expiry,
        style=style,
        source="test",
    )
    s.add(contract)
    s.flush()
    return contract


def add_snapshot(
    s,
    underlying: Instrument,
    contract: OptionContract,
    ts: dt.datetime,
    bid: str | None,
    ask: str | None,
    **extra,
) -> None:
    s.add(
        OptionChainSnapshot(
            underlying_id=underlying.id,
            snapshot_ts=ts,
            contract_id=contract.instrument_id,
            bid=Decimal(bid) if bid is not None else None,
            ask=Decimal(ask) if ask is not None else None,
            currency="USD",
            source="test-chain",
            **extra,
        )
    )


def add_close(s, inst: Instrument, day: dt.date, close: str) -> None:
    s.add(
        PriceDaily(
            instrument_id=inst.id,
            trade_date=day,
            close=Decimal(close),
            currency="USD",
            source="test-prices",
        )
    )


def clear_rates(s, curve_id: str = "UST") -> None:
    """Remove every stored point of a curve, so a test can start with no rate."""
    s.query(YieldCurve).filter_by(curve_id=curve_id).delete()
    s.flush()


def add_rate(s, day: dt.date, tenors: dict[int, str], curve_id: str = "UST") -> None:
    s.query(YieldCurve).filter_by(curve_id=curve_id, curve_date=day).delete()
    for months, rate in tenors.items():
        s.add(
            YieldCurve(
                curve_id=curve_id,
                curve_date=day,
                tenor_months=months,
                rate=Decimal(rate),
                source="test-curve",
            )
        )


def add_surface(s, underlying: Instrument, as_of: dt.datetime) -> VolSurface:
    surface = VolSurface(
        underlying_id=underlying.id,
        as_of_ts=as_of,
        model="svi",
        params={},
        inputs_hash="test",
        source="test-fit",
    )
    s.add(surface)
    s.flush()
    return surface


def add_surface_input(s, surface: VolSurface, expiry: dt.date, **fields) -> None:
    defaults = {
        "forward": Decimal("100.5"),
        "strikes": [Decimal("95"), Decimal("100")],
        "implied_dividend": Decimal("0.01"),
        "source": "test-fit",
    }
    defaults.update(fields)
    s.add(VolSurfaceInput(surface_id=surface.id, expiry=expiry, **defaults))


def add_grid(
    s,
    underlying: Instrument,
    day: dt.date,
    tenor: str,
    bucket: str,
    iv: str,
) -> None:
    s.add(
        VolGridDaily(
            underlying_id=underlying.id,
            grid_date=day,
            tenor=tenor,
            delta_bucket=bucket,
            iv=Decimal(iv),
            source="test-grid",
        )
    )


def add_metrics(s, underlying: Instrument, day: dt.date, **fields) -> None:
    defaults = {"source": "test-metrics"}
    defaults.update(fields)
    s.add(VolMetricsDaily(underlying_id=underlying.id, metrics_date=day, **defaults))


@pytest.fixture(autouse=True)
def _no_network_loads(monkeypatch):
    """API tests never reach the price, SEC or chain sources.

    A section the test does not seed reports its normal "nothing stored" reason.
    """
    from app.worker import ondemand

    def _stub(section, instrument_id):
        return ondemand.Loaded(section, True)

    monkeypatch.setattr(ondemand, "ensure", _stub)
