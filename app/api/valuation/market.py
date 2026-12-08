"""Market inputs for a run: risk-free rate, equity risk premium, price and beta.

Rates come from stored series (``econ.observations``). Beta is fetched from Yahoo
(through ``platform_data``, unofficial and labelled so) and kept in the run's inputs.
Nothing is substituted: a missing input is returned as ``None`` and the run says so.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

from platform_data.adapters.yahoo_quote import lookup_beta
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.db.models_econ import Observation
from app.api.db.models_market import PriceDaily, QuoteSnapshot
from app.api.valuation.assumptions import Market

RF_SERIES = "DGS10"  # FRED 10-year Treasury constant maturity, percent
ERP_SERIES = "damodaran.erp.implied_fcfe"  # Damodaran implied ERP, fraction
BETA_MAX_AGE = dt.timedelta(hours=24)


def _latest(session: Session, series_id: str) -> tuple[Decimal, dt.date] | None:
    row = session.execute(
        select(Observation.value, Observation.obs_date)
        .where(Observation.series_id == series_id, Observation.value.is_not(None))
        .order_by(Observation.obs_date.desc(), Observation.vintage.desc())
        .limit(1)
    ).first()
    return (row[0], row[1]) if row else None


def last_price(session: Session, instrument_id: int) -> tuple[Decimal, dt.date] | None:
    """Latest daily close, else the latest stored quote."""
    row = session.execute(
        select(PriceDaily.close, PriceDaily.trade_date)
        .where(PriceDaily.instrument_id == instrument_id)
        .order_by(PriceDaily.trade_date.desc())
        .limit(1)
    ).first()
    if row:
        return row[0], row[1]
    quote = session.execute(
        select(QuoteSnapshot.last, QuoteSnapshot.ts)
        .where(
            QuoteSnapshot.instrument_id == instrument_id,
            QuoteSnapshot.last.is_not(None),
        )
        .order_by(QuoteSnapshot.ts.desc())
        .limit(1)
    ).first()
    return (quote[0], quote[1].date()) if quote else None


def closes(session: Session, instrument_id: int, limit: int = 260) -> list[Decimal]:
    rows = session.scalars(
        select(PriceDaily.close)
        .where(PriceDaily.instrument_id == instrument_id)
        .order_by(PriceDaily.trade_date.desc())
        .limit(limit)
    ).all()
    return list(reversed(rows))


def load_market(
    session: Session,
    instrument_id: int,
    symbol: str,
    stored_beta: tuple[Decimal | None, dt.datetime | None],
    now: dt.datetime,
) -> Market:
    rf = _latest(session, RF_SERIES)
    erp = _latest(session, ERP_SERIES)
    price = last_price(session, instrument_id)
    beta_raw, fetched_at = stored_beta
    if beta_raw is None or fetched_at is None or now - fetched_at > BETA_MAX_AGE:
        fresh = lookup_beta(symbol)
        if fresh is not None:
            beta_raw = fresh
    return Market(
        rf=None if rf is None else rf[0] / 100,  # DGS10 is stored in percent
        rf_date=None if rf is None else rf[1],
        erp=None if erp is None else erp[0],
        erp_date=None if erp is None else erp[1],
        beta_raw=beta_raw,
        price=None if price is None else price[0],
        price_date=None if price is None else price[1],
    )
