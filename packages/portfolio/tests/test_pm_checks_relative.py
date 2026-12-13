from datetime import date, timedelta
from decimal import Decimal as D

from portfolio import checks
from portfolio.statistics import attribute_pnl, drawdown_series, relative_stats

LIM = checks.Limits()


def _series(vals):
    d0 = date(2026, 1, 1)
    return {d0 + timedelta(days=i): D(v) for i, v in enumerate(vals)}


def test_relative_needs_min_obs():
    r = relative_stats(_series(["0.01"] * 5), _series(["0.01"] * 5), D("0.04"))
    assert r.n == 5 and r.alpha is None and r.tracking_error is None


def test_relative_identical_series_has_zero_active_risk():
    vals = ["0.01", "-0.02", "0.015", "0.0"] * 6
    r = relative_stats(_series(vals), _series(vals), D(0))
    assert r.tracking_error is None and r.information_ratio is None
    assert r.alpha is not None and abs(r.alpha) < D("1e-20")


def test_relative_active_return():
    bench = ["0.01", "-0.02", "0.015", "0.0"] * 6
    port = [str(D(b) + D("0.001")) for b in bench]
    r = relative_stats(_series(port), _series(bench), D(0))
    assert r.alpha is not None and r.alpha > 0


def test_drawdown_series():
    idx = [
        (date(2026, 1, i + 1), D(w)) for i, w in enumerate(["1", "1.2", "0.9", "1.2"])
    ]
    dd = [v for _, v in drawdown_series(idx)]
    assert dd == [D(0), D(0), D("-0.25"), D(0)]


def test_attribute_pnl_sorted_with_share():
    rows = attribute_pnl([("Tech", D(30)), ("Energy", D(-10)), ("Tech", D(10))])
    assert rows[0] == ("Tech", D(40), D("0.8"))
    assert rows[1] == ("Energy", D(-10), D("-0.2"))
    assert attribute_pnl([("A", D(0))])[0][2] is None


def test_concentration_levels():
    assert checks.single_name({"A": D(5)}, LIM).status == "pass"
    assert checks.single_name({"A": D(9)}, LIM).status == "warn"
    assert checks.single_name({"A": D(11)}, LIM).status == "fail"
    assert checks.single_name({}, LIM).status == "na"
    assert checks.sector_limit({"Unclassified": D(90)}, LIM).status == "na"
    assert checks.sector_limit({"Tech": D(35)}, LIM).status == "fail"


def test_drift_drawdown_var():
    assert checks.target_drift({"EQUITY": D(70)}, {}, LIM).status == "na"
    assert (
        checks.target_drift({"EQUITY": D(70)}, {"EQUITY": D(60)}, LIM).status == "fail"
    )
    assert checks.target_drift({}, {"CASH": D(2)}, LIM).status == "pass"
    assert checks.drawdown(None, LIM).status == "na"
    assert checks.drawdown(D("-16"), LIM).status == "fail"
    assert checks.var_check(D("-1"), LIM).status == "pass"
    assert checks.var_check(D("-3.5"), LIM).status == "fail"


def test_tp_sl_triggers():
    out = checks.tp_sl_triggers(
        [
            ("A", D(100), D(120), D(90), "long"),
            ("B", D(85), D(120), D(90), "long"),
            ("C", D(91), D(120), D(90), "long"),
            ("D", D(130), D(120), D(90), "long"),
            ("E", D(125), D(100), D(120), "short"),
            ("F", None, D(1), None, "long"),
        ]
    )
    assert [r.status for r in out] == ["pass", "fail", "warn", "fail", "fail", "na"]
