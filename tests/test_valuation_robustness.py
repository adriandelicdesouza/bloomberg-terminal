"""Guards added by the valuation-robustness PR: stale market inputs and undefined
terminal-value share. Pure functions only; no database."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal as D
from types import SimpleNamespace

from app.api.routers.val import _terminal_share
from app.api.valuation.assumptions import (
    PRICE_MAX_AGE_DAYS,
    RF_MAX_AGE_DAYS,
    Market,
    staleness_flags,
)

TODAY = dt.date(2026, 12, 22)


def _market(price_date: dt.date | None, rf_date: dt.date | None) -> Market:
    return Market(
        rf=D("0.04"),
        rf_date=rf_date,
        erp=D("0.05"),
        erp_date=TODAY,
        beta_raw=D("1"),
        price=D("100"),
        price_date=price_date,
    )


def test_fresh_price_and_rate_not_flagged() -> None:
    m = _market(TODAY - dt.timedelta(days=PRICE_MAX_AGE_DAYS), TODAY)
    assert staleness_flags(m, TODAY) == []


def test_old_price_flagged() -> None:
    m = _market(TODAY - dt.timedelta(days=PRICE_MAX_AGE_DAYS + 1), TODAY)
    assert staleness_flags(m, TODAY) == ["price_stale"]


def test_old_rate_flagged() -> None:
    m = _market(TODAY, TODAY - dt.timedelta(days=RF_MAX_AGE_DAYS + 1))
    assert staleness_flags(m, TODAY) == ["rf_stale"]


def test_missing_dates_are_not_flagged_here() -> None:
    # Missing inputs are refused by derive(); this helper only judges ages it can see.
    assert staleness_flags(_market(None, None), TODAY) == []


def test_terminal_share_zero_total_is_undefined() -> None:
    res = SimpleNamespace(sum_pv_flows=D(0), pv_terminal=D(0))
    assert _terminal_share(res) is None


def test_terminal_share_normal() -> None:
    res = SimpleNamespace(sum_pv_flows=D(300), pv_terminal=D(100))
    assert _terminal_share(res) == D("0.25")
