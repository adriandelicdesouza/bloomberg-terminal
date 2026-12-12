"""Pure helpers behind the PORT Holdings, Allocation and Stats changes (#608)."""

from datetime import date
from decimal import Decimal as D

from app.api.routers import pf_holdings, pf_statistics


def test_fv_gap_pct():
    assert pf_holdings.fv_gap_pct(D(120), D(100)) == D(20)
    assert pf_holdings.fv_gap_pct(D(80), D(100)) == D(-20)
    assert pf_holdings.fv_gap_pct(None, D(100)) is None
    assert pf_holdings.fv_gap_pct(D(1), D(0)) is None


def test_fv_and_levels_unavailable_without_run():
    fv, tp, sl, near = pf_holdings._fv_and_levels(
        None, None, {"status": "ok", "value": "10"}
    )
    assert fv["status"] == "unavailable" and tp is None and sl is None and not near


def test_fv_and_levels_near_sl_long_and_short():
    last = {"status": "ok", "value": "100"}
    _, tp, sl, near = pf_holdings._fv_and_levels(None, (D(130), D(99), "long"), last)
    assert near and tp["value"] == "130" and sl["value"] == "99"
    _, _, _, near = pf_holdings._fv_and_levels(None, (None, D(101), "short"), last)
    assert near
    _, _, _, near = pf_holdings._fv_and_levels(None, (None, D(80), "long"), last)
    assert not near


def test_target_key_and_lookback():
    assert pf_holdings._target_key("group", "CASH") == ("class", "CASH")
    assert pf_holdings._target_key("subgroup", "Tech") == ("custom", "subgroup:Tech")
    today = date(2026, 12, 12)
    assert pf_statistics.lookback_start("all", today) is None
    assert pf_statistics.lookback_start("ytd", today) == date(2026, 1, 1)
    assert pf_statistics.lookback_start("1y", today) == date(2025, 12, 12)
