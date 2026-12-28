"""Hand-worked checks for peer-implied value per share (#744). Decimal only."""

from dataclasses import replace
from decimal import Decimal as D

from erp_engine.multiples import Fundamentals

from app.api.valuation.comps_bridge import (
    bridge,
    implied_values,
    percentile,
    premium_pct,
)

SUBJECT = Fundamentals(
    ticker="SUBJ",
    price=D("10"),
    diluted_shares=D("100"),
    total_debt=D("200"),
    cash=D("50"),
    ltm_revenue=D("1000"),
    ltm_ebitda=D("100"),
    ltm_eps=D("2"),
    source="test",
    as_of="2026-12-01",
)


def test_percentile_interpolates():
    vals = [D("10"), D("20"), D("30"), D("40")]
    assert percentile(vals, D("0.5")) == D("25")
    assert percentile(vals, D("0.25")) == D("17.5")
    assert percentile(vals, D("0.75")) == D("32.5")
    assert percentile([D("7")], D("0.25")) == D("7")
    assert percentile([], D("0.5")) is None


def test_implied_per_share_hand_worked():
    out = implied_values(
        SUBJECT,
        {
            "EV/EBITDA": [D("8"), D("10"), D("12")],
            "P/E": [D("10"), D("20")],
            "EV/Sales": [],
        },
    )
    # median 10x: EV 1000, equity 1000 - 200 + 50 = 850, / 100 shares = 8.5
    assert out["EV/EBITDA"]["median"] == "8.5000"
    # p25 9x: 900 - 150 = 750 -> 7.5; p75 11x: 1100 - 150 = 950 -> 9.5
    assert (out["EV/EBITDA"]["p25"], out["EV/EBITDA"]["p75"]) == ("7.5000", "9.5000")
    # P/E median 15 x EPS 2 = 30
    assert out["P/E"]["median"] == "30.0000" and out["P/E"]["count"] == 2
    assert out["EV/Sales"]["status"] == "unavailable"


def test_non_positive_equity_and_missing_metric_are_unavailable():
    cheap = implied_values(SUBJECT, {"EV/EBITDA": [D("1")]})
    assert cheap["EV/EBITDA"]["status"] == "unavailable"
    assert "not positive" in cheap["EV/EBITDA"]["reason"]
    loss = replace(SUBJECT, ltm_eps=D("-1"), ltm_ebitda=None)
    out = implied_values(loss, {"P/E": [D("10")], "EV/EBITDA": [D("10")]})
    assert out["P/E"]["status"] == "unavailable"
    assert out["EV/EBITDA"]["status"] == "unavailable"


def test_bridge_premium_vs_dcf():
    dcf = {"status": "ok", "fair_value": "10.0000", "p10": None, "p90": None}
    b = bridge(SUBJECT, {"EV/EBITDA": [D("10")]}, dcf)
    assert b["implied"]["EV/EBITDA"]["median_vs_dcf_pct"] == "-15.00"
    assert premium_pct("5", D("0")) is None
