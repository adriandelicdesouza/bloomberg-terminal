"""Portfolio statistics: hand-checkable series, exact Decimal expectations."""

from datetime import date, timedelta
from decimal import Decimal as D

import pytest
from portfolio.statistics import (
    MIN_OBS,
    DayReturn,
    daily_returns,
    max_drawdown,
    pair_stats,
    summarise,
    trading_days,
    wealth_index,
)

START = date(2026, 1, 1)


def day(i: int) -> date:
    return START + timedelta(days=i)


def rets(values):
    return [DayReturn(day(i + 1), D(str(v))) for i, v in enumerate(values)]


def test_deposit_is_not_a_return():
    nav = [(day(0), D(100)), (day(1), D(150)), (day(2), D(159))]
    flows = {day(1): D(50)}  # 50 deposited on day 1: 100 -> 150 is all deposit
    out = daily_returns(nav, flows)
    assert [r.ret for r in out] == [D(0), D("0.06")]


def test_max_drawdown_peak_to_trough():
    idx = wealth_index(START, rets([0.10, -0.20, 0.05, -0.10]))
    worst, peak, trough, current = max_drawdown(idx)
    # wealth 1.10, 0.88, 0.924, 0.8316: the largest fall is day-1 peak to day 4.
    assert worst.quantize(D("0.0001")) == D("-0.2440")
    assert peak == day(1)
    assert trough == day(4)
    assert current < 0


def test_no_loss_means_no_drawdown():
    idx = wealth_index(START, rets([0.01, 0.02]))
    worst, *_ = max_drawdown(idx)
    assert worst == 0


def test_ratios_need_minimum_observations():
    s = summarise(START, rets([0.01] * (MIN_OBS - 1)), D(0))
    assert s is not None
    assert (
        s.sharpe is None
        and s.sortino is None
        and s.volatility is None
        and s.var_95 is None
    )
    assert s.total_return > 0  # totals are still shown


def test_sharpe_and_sortino_on_a_known_series():
    values = [0.01, -0.01] * 15  # mean 0, sd ~0.0103, downside dev > 0
    s = summarise(START, rets(values), D(0))
    assert s is not None and s.sharpe is not None and s.sortino is not None
    assert abs(s.sharpe) < D("0.0001")  # zero mean excess return -> zero Sharpe
    assert abs(s.sortino) < D("0.0001")


def test_positive_drift_gives_positive_ratios():
    values = [0.02, 0.01, 0.015, -0.005] * 10
    s = summarise(START, rets(values), D("0.0"))
    assert (
        s is not None
        and s.sharpe > 0
        and s.sortino is not None
        and s.sortino > s.sharpe > 0
    )
    assert s.best_day == D("0.02") and s.worst_day == D("-0.005")
    assert s.pct_positive == D("0.75")


def test_sortino_is_undefined_without_any_loss():
    s = summarise(START, rets([0.01] * 25), D(0))
    assert s is not None and s.sortino is None


def test_var95_is_the_5th_percentile_loss():
    values = [-0.02] * 4 + [0.01] * 36  # 40 returns; the 5th percentile is the -2% loss
    s = summarise(START, rets(values), D(0))
    assert s is not None and s.var_95 == D("0.02")


def test_var95_is_negative_when_the_5th_percentile_is_a_gain():
    values = [-0.05] + [0.01] * 39  # only one loss, so the 5th percentile is a gain
    s = summarise(START, rets(values), D(0))
    assert s is not None and s.var_95 == D("-0.01")


def test_calmar_uses_cagr_over_max_drawdown():
    values = [0.02] * 20 + [-0.10] + [0.02] * 20
    s = summarise(START, rets(values), D(0))
    assert s is not None and s.calmar is not None
    assert s.calmar == s.cagr / -s.max_drawdown


def test_empty_series_has_no_summary():
    assert summarise(START, [], D(0)) is None


def test_pair_stats_correlation_and_beta_on_overlap():
    bench = {day(i): D(str((i % 7) - 3)) / 100 for i in range(30)}
    port = {d: v * 2 for d, v in bench.items()}  # perfectly correlated, beta 2
    corr, beta, overlap = pair_stats(port, bench)
    assert overlap == 30
    assert corr == pytest.approx(1, abs=D("0.000001"))
    assert beta == pytest.approx(2, abs=D("0.000001"))


def test_pair_stats_short_overlap_is_unavailable():
    a = {day(i): D("0.01") * i for i in range(5)}
    corr, beta, overlap = pair_stats(a, a)
    assert (corr, beta, overlap) == (None, None, 5)


def test_trading_days_drops_prefunding_and_weekends_and_moves_flows():
    fri, sat, sun, mon, tue = (date(2026, 12, d) for d in (4, 5, 6, 7, 8))
    nav = [
        (date(2026, 12, 2), D(0)),  # before funding
        (date(2026, 12, 3), D(0)),
        (fri, D(100)),
        (sat, D(100)),
        (sun, D(100)),
        (mon, D(160)),
        (tue, D(161)),
    ]
    kept, flows = trading_days(nav, {fri: D(100), sat: D(50)})
    assert [d for d, _ in kept] == [fri, mon, tue]
    # The funding day is not a return; the Saturday deposit moves to Monday.
    assert flows == {mon: D(50)}
    out = daily_returns(kept, flows)
    assert [r.day for r in out] == [mon, tue]
    assert out[0].ret == D("0.1")


def test_trading_days_never_funded_is_empty():
    assert trading_days([(date(2026, 12, 7), D(0))], {}) == ([], {})
