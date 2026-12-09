"""Store a fitted SVI/SSVI/raw_interp surface in market.vol_surfaces (#108).

Runs only when PF_TEST_DATABASE_URL names a disposable, fresh Postgres 17 database,
because the
fixture migrates it to head and deletes its own rows. Skipped otherwise.
"""

from __future__ import annotations

import datetime as dt
import math
import os
from pathlib import Path

import numpy as np
import pytest
from options_platform.surface.ssvi import fit_ssvi_surface, ssvi_total_variance
from options_platform.surface.svi import SliceInput, SVIParams, fit_surface

# Synthetic chain helpers, mirrored from packages/options/tests/surface_fixtures.py (not
# importable
# from the root test run).
SPOT = 100.0
RATE = 0.04
LOG_MONEYNESS = [-0.40 + 0.04 * i for i in range(21)]
T_1M = 30 / 365
T_3M = 91 / 365
T_1Y = 1.0
TRUE_SLICES = {
    T_1M: SVIParams(a=0.001, b=0.06, rho=-0.30, m=0.00, sigma=0.15),
    T_3M: SVIParams(a=0.004, b=0.06, rho=-0.30, m=0.00, sigma=0.15),
    T_1Y: SVIParams(a=0.020, b=0.08, rho=-0.35, m=0.02, sigma=0.20),
}


def forward_for(t: float, rate: float = RATE, div_yield: float = 0.01) -> float:
    return SPOT * math.exp((rate - div_yield) * t)


def ivs_from_params(params: SVIParams, t: float, forward: float):
    strikes = [forward * math.exp(k) for k in LOG_MONEYNESS]
    ivs = [math.sqrt(float(params.total_variance(k)) / t) for k in LOG_MONEYNESS]
    return tuple(strikes), tuple(ivs)


DB_URL = os.environ.get("PF_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not DB_URL, reason="set PF_TEST_DATABASE_URL to a disposable Postgres 17 database"
)

AS_OF = dt.datetime(2026, 12, 7, 15, tzinfo=dt.UTC)
DATES = {
    T_1M: dt.date(2027, 1, 6),
    T_3M: dt.date(2027, 3, 8),
    T_1Y: dt.date(2027, 12, 7),
}


def _svi_inputs() -> list[SliceInput]:
    out = []
    for t, p in TRUE_SLICES.items():
        F = forward_for(t)
        strikes, ivs = ivs_from_params(p, t, F)
        out.append(SliceInput(t, F, strikes, ivs))
    return out


def _ssvi_inputs() -> list[SliceInput]:
    rho, eta, gamma = -0.4, 0.9, 0.5
    out = []
    for t, theta in zip((T_1M, T_3M, T_1Y), (0.0035, 0.0095, 0.030), strict=True):
        F = forward_for(t)
        strikes = tuple(F * np.exp(k) for k in LOG_MONEYNESS)
        ivs = tuple(
            float(np.sqrt(ssvi_total_variance(k, theta, rho, eta, gamma) / t))
            for k in LOG_MONEYNESS
        )
        out.append(SliceInput(t, F, strikes, ivs))
    return out


@pytest.fixture
def session(monkeypatch):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker

    root = Path(__file__).resolve().parents[1]
    url = DB_URL.replace("postgresql://", "postgresql+psycopg://", 1)
    monkeypatch.setenv("DATABASE_URL", url)
    command.upgrade(Config(str(root / "app" / "migrations" / "alembic.ini")), "head")
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO ref.currencies (code, name, minor_units, source, "
                "retrieved_at)"
                " VALUES ('USD', 'US Dollar', 2, 'test', now()) ON CONFLICT DO NOTHING"
            )
        )
    sess = sessionmaker(bind=engine)()
    try:
        yield sess
    finally:
        sess.rollback()
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM market.vol_surface_inputs"))
            conn.execute(text("DELETE FROM market.vol_surfaces"))
            conn.execute(
                text("DELETE FROM ref.instruments WHERE display_symbol = 'TSTSURF'")
            )
        sess.close()
        engine.dispose()


def _underlying(session) -> int:
    from sqlalchemy import text

    return session.execute(
        text(
            "INSERT INTO ref.instruments (kind, display_symbol, name, native_currency, "
            "is_active,"
            " source, retrieved_at) VALUES ('equity', 'TSTSURF', 'Synthetic test', "
            "'USD', true,"
            " 'test', now()) RETURNING id"
        )
    ).scalar_one()


def test_svi_surface_round_trip(session):
    from app.api.db.models_market import VolSurface as Row
    from app.api.db.models_market import VolSurfaceInput as InputRow
    from app.api.db.vol_surface_store import store_vol_surface

    inputs = _svi_inputs()
    surface = fit_surface(inputs)
    assert surface.model == "svi"
    sid = store_vol_surface(
        session,
        underlying_id=_underlying(session),
        as_of_ts=AS_OF,
        surface=surface,
        inputs=inputs,
        expiry_dates=DATES,
        source="test:synthetic",
    )
    session.commit()
    row = session.get(Row, sid)
    assert row.model == "svi"
    assert row.params == surface.to_record()
    assert row.arbitrage_checks["passed"] is True
    assert row.arbitrage_checks["reasons"] == []
    rows = (
        session.query(InputRow)
        .filter_by(surface_id=sid)
        .order_by(InputRow.expiry)
        .all()
    )
    assert [r.expiry for r in rows] == [DATES[T_1M], DATES[T_3M], DATES[T_1Y]]
    assert float(rows[0].expiry_years) == pytest.approx(T_1M, abs=1e-8)
    assert float(rows[0].fit_rmse) < 1e-6
    assert len(rows[0].strikes) == len(LOG_MONEYNESS)


def test_ssvi_surface_stores_global_params(session):
    from app.api.db.models_market import VolSurface as Row
    from app.api.db.vol_surface_store import store_vol_surface

    inputs = _ssvi_inputs()
    surface = fit_ssvi_surface(inputs)
    assert surface.model == "ssvi"
    sid = store_vol_surface(
        session,
        underlying_id=_underlying(session),
        as_of_ts=AS_OF,
        surface=surface,
        inputs=inputs,
        expiry_dates=DATES,
        source="test:synthetic",
    )
    session.commit()
    row = session.get(Row, sid)
    assert row.model == "ssvi"
    assert row.params["ssvi"]["rho"] == pytest.approx(-0.4, abs=1e-6)
    assert len(row.params["ssvi"]["atm_total_variance"]) == 3


def test_rejected_surface_is_stored_as_raw_interp_with_reasons(session):
    from app.api.db.models_market import VolSurface as Row
    from app.api.db.models_market import VolSurfaceInput as InputRow
    from app.api.db.vol_surface_store import store_vol_surface

    inputs = _svi_inputs()
    # The 3M expiry is given less total variance than the 1M expiry at every strike.
    bad = SVIParams(a=0.0, b=0.06, rho=-0.30, m=0.00, sigma=0.15)
    F = forward_for(T_3M)
    strikes, ivs = ivs_from_params(bad, T_3M, F)
    inputs[1] = SliceInput(T_3M, F, strikes, ivs)
    surface = fit_surface(inputs)
    assert surface.model == "raw_interp"
    sid = store_vol_surface(
        session,
        underlying_id=_underlying(session),
        as_of_ts=AS_OF,
        surface=surface,
        inputs=inputs,
        expiry_dates=DATES,
        source="test:synthetic",
    )
    session.commit()
    row = session.get(Row, sid)
    assert row.model == "raw_interp"
    assert row.arbitrage_checks["passed"] is False
    assert any("calendar arbitrage" in r for r in row.arbitrage_checks["reasons"])
    assert "ssvi" not in row.params
    fits = [r.fit_rmse for r in session.query(InputRow).filter_by(surface_id=sid).all()]
    assert all(f is not None for f in fits)


def test_missing_source_is_refused(session):
    from app.api.db.vol_surface_store import store_vol_surface

    inputs = _svi_inputs()
    with pytest.raises(ValueError, match="source"):
        store_vol_surface(
            session,
            underlying_id=1,
            as_of_ts=AS_OF,
            surface=fit_surface(inputs),
            inputs=inputs,
            expiry_dates=DATES,
            source=" ",
        )
