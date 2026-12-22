"""Hand-worked checks for erp_engine.multiples (issue #719)."""

from dataclasses import replace
from decimal import Decimal as D

from erp_engine.multiples import (
    Deal,
    Fundamentals,
    peer_multiples,
    peer_table,
    precedent_multiples,
    summarize,
)


def _f(**kw) -> Fundamentals:
    base = dict(
        ticker="AAA",
        price=D("20"),
        diluted_shares=D("1000"),
        total_debt=D("5000"),
        cash=D("1000"),
        ltm_revenue=D("12000"),
        ltm_ebitda=D("2000"),
        ltm_eps=D("1.6"),
        source="test",
        as_of="2026-12-01",
    )
    base.update(kw)
    return Fundamentals(**base)


def test_hand_worked_peer_multiples():
    # market cap 20 * 1000 = 20000; EV = 20000 + 5000 - 1000 = 24000
    m = peer_multiples(_f())
    assert m["EV/EBITDA"].value == D("12.00")  # 24000 / 2000
    assert m["EV/Sales"].value == D("2.00")  # 24000 / 12000
    assert m["P/E"].value == D("12.50")  # 20 / 1.6


def test_missing_input_is_none_with_reason_not_zero():
    m = peer_multiples(_f(ltm_ebitda=None, ltm_eps=None))
    assert m["EV/EBITDA"].value is None
    assert "LTM EBITDA" in m["EV/EBITDA"].reason
    assert m["P/E"].value is None
    assert "LTM diluted EPS" in m["P/E"].reason
    assert m["EV/Sales"].value == D("2.00")


def test_missing_debt_blocks_ev_multiples():
    m = peer_multiples(_f(total_debt=None))
    assert m["EV/EBITDA"].value is None
    assert "total debt" in m["EV/EBITDA"].reason
    assert m["P/E"].value == D("12.50")  # P/E does not need EV


def test_non_positive_denominator_is_not_meaningful():
    m = peer_multiples(_f(ltm_ebitda=D("-50"), ltm_eps=D("0")))
    assert m["EV/EBITDA"].value is None and m["EV/EBITDA"].reason.startswith("n/m")
    assert m["P/E"].value is None and m["P/E"].reason.startswith("n/m")


def test_precedent_multiples_hand_worked():
    deal = Deal(
        target="Target Co",
        announced="2026-06-01",
        enterprise_value=D("900"),
        ltm_revenue=D("300"),
        ltm_ebitda=D("90"),
        source="manual: press release",
        as_of="2026-06-01",
    )
    m = precedent_multiples(deal)
    assert m["EV/LTM revenue"].value == D("3.00")
    assert m["EV/LTM EBITDA"].value == D("10.00")
    no_ebitda = replace(deal, ltm_ebitda=None)
    assert precedent_multiples(no_ebitda)["EV/LTM EBITDA"].value is None


def test_summary_median_mean_even_and_odd():
    odd = summarize([D("10"), D("12"), D("30")])
    assert odd["median"] == D("12.00") and odd["count"] == 3
    assert odd["high"] == D("30.00") and odd["low"] == D("10.00")
    assert odd["mean"] == D("17.33")
    even = summarize([D("10"), D("12"), D("30"), D("40")])
    assert even["median"] == D("21.00")
    empty = summarize([])
    assert empty["median"] is None and empty["count"] == 0


def test_peer_table_stats_skip_unavailable():
    rows = {
        "AAA": _f(),
        "BBB": _f(ticker="BBB", ltm_ebitda=None),
    }
    table, stats = peer_table(rows)
    assert table["BBB"]["EV/EBITDA"].value is None
    assert stats["EV/EBITDA"]["count"] == 1
    assert stats["EV/EBITDA"]["median"] == D("12.00")
    assert stats["P/E"]["count"] == 2
