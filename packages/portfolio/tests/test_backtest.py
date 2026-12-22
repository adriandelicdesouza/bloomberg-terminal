"""Equity backtest: no lookahead, costs, known-answer maths, Decimal."""

from datetime import date, datetime, timedelta
from decimal import Decimal as D

import pytest
from portfolio.backtest import (
    BacktestError,
    BuyAndHold,
    Costs,
    PriceBar,
    PriceSeries,
    SmaCross,
    run_backtest,
)

T0 = date(2026, 1, 1)
RETRIEVED = datetime(2026, 12, 20, 12, 0)


def series_of(closes, start=T0):
    bars = tuple(
        PriceBar(start + timedelta(days=i), D(str(c))) for i, c in enumerate(closes)
    )
    return PriceSeries(
        instrument="TEST", bars=bars, source="unit-fixture", retrieved_at=RETRIEVED
    )


class Recorder:
    """Rule that records what it was shown and returns a fixed weight."""

    name = "recorder"

    def __init__(self, weight=D(1)):
        self.w = weight
        self.seen = []

    def weight(self, history):
        self.seen.append((len(history), history[-1].day))
        return self.w


# ---- causality -------------------------------------------------------------


def test_signal_on_day_t_sees_only_data_up_to_t():
    rule = Recorder()
    closes = [100, 101, 102, 103, 104]
    run_backtest(series_of(closes), rule, Costs(fx_fee=D(0)))
    assert len(rule.seen) == len(closes) - 1  # no decision on the final bar
    for i, (n, last_day) in enumerate(rule.seen):
        assert n == i + 1  # exactly bars 0..i
        assert last_day == T0 + timedelta(days=i)


def test_changing_future_prices_does_not_change_earlier_decisions():
    base = [100, 101, 99, 105, 107, 103, 110, 108, 112, 111]
    changed = base[:6] + [1, 500, 2, 400]  # only days 6 onward differ
    sma = SmaCross(fast=2, slow=3)
    a = run_backtest(series_of(base), sma, Costs(fx_fee=D(0)))
    b = run_backtest(series_of(changed), sma, Costs(fx_fee=D(0)))
    # Decisions for days 0..5 depend only on closes 0..5, so they match exactly.
    assert a.days[:6] == b.days[:6]


def test_weight_on_day_t_is_traded_at_close_t_and_earns_next_return():
    res = run_backtest(series_of([100, 110, 99]), BuyAndHold(), Costs(fx_fee=D(0)))
    assert res.net_index[1][1] == D("1.1")
    assert res.days[0].weight == D(1)


def test_rule_outside_unit_interval_is_rejected():
    class Bad:
        name = "bad"

        def weight(self, history):
            return D("1.5")

    with pytest.raises(BacktestError):
        run_backtest(series_of([1, 2, 3]), Bad())


# ---- costs and maths --------------------------------------------------------


def test_buy_and_hold_known_answer_no_cost():
    res = run_backtest(series_of([100, 110, 99]), BuyAndHold(), Costs(fx_fee=D(0)))
    assert res.net_total_return == D("-0.01")
    assert res.gross_total_return == D("-0.01")
    assert res.trades == 1
    assert res.total_cost == 0


def test_entry_pays_fx_fee_on_full_notional():
    res = run_backtest(series_of([100, 100, 100]), BuyAndHold(), Costs())
    assert res.days[0].cost == D("0.02")
    assert res.net_total_return == D("-0.02")
    assert res.gross_total_return == 0


def test_cost_applies_to_both_buy_and_sell_sides():
    # Rises then falls: long at close 1 (fast 105 > slow 102.5), out at close 3.
    closes = [100, 105, 110, 90, 80]
    rule = SmaCross(fast=1, slow=2)
    res = run_backtest(series_of(closes), rule, Costs())
    traded = [d for d in res.days if d.turnover > 0]
    assert res.trades == len(traded) == 2
    assert [d.day for d in traded] == [T0 + timedelta(days=1), T0 + timedelta(days=3)]
    assert all(d.cost == d.turnover * D("0.02") for d in traded)


def test_commission_defaults_to_not_set_and_is_reported():
    res = run_backtest(series_of([1, 2, 3]), BuyAndHold(), Costs(fx_fee=D(0)))
    assert res.cost_assumptions["commission_per_trade"] == "not set"
    assert res.cost_assumptions["fx_fee_per_side"] == "0"


def test_commission_when_set_is_charged_per_trade():
    res = run_backtest(
        series_of([100, 100, 100]),
        BuyAndHold(),
        Costs(fx_fee=D(0), commission=D("0.001")),
    )
    assert res.days[0].cost == D("0.001")


def test_sharpe_and_drawdown_known_answer():
    # Net index 1, 2, 1, 2: returns +100%, -50%, +100%. Worst drawdown is -50%.
    res = run_backtest(series_of([1, 2, 1, 2]), BuyAndHold(), Costs(fx_fee=D(0)))
    assert res.max_drawdown == D("-0.5")
    assert res.drawdown_peak == T0 + timedelta(days=1)
    assert res.drawdown_trough == T0 + timedelta(days=2)
    assert res.net_sharpe is not None and res.net_sharpe > 0


def test_sharpe_none_for_flat_returns():
    res = run_backtest(series_of([5, 5, 5]), BuyAndHold(), Costs(fx_fee=D(0)))
    assert res.net_sharpe is None


def test_warmup_keeps_sma_in_cash_and_never_trades():
    res = run_backtest(series_of([1, 2, 3, 4]), SmaCross(fast=2, slow=10), Costs())
    assert res.trades == 0
    assert res.net_total_return == 0


# ---- data vintage and validation -------------------------------------------


def test_result_states_data_vintage():
    res = run_backtest(series_of([1, 2, 3]), BuyAndHold())
    assert res.data_source == "unit-fixture"
    assert res.data_retrieved_at == RETRIEVED
    assert res.start == T0
    assert res.end == T0 + timedelta(days=2)
    assert res.data_adjusted is False


def test_outputs_are_decimal_not_float():
    res = run_backtest(series_of([10, 11, 12]), SmaCross(fast=1, slow=2), Costs())
    for v in (
        res.net_total_return,
        res.gross_total_return,
        res.max_drawdown,
        res.total_cost,
    ):
        assert isinstance(v, D)
    assert all(isinstance(p[1], D) for p in res.net_index)


def test_gap_or_unsorted_days_are_rejected():
    bars = (PriceBar(T0, D(1)), PriceBar(T0, D(2)))
    s = PriceSeries("X", bars, "src", RETRIEVED)
    with pytest.raises(BacktestError):
        run_backtest(s, BuyAndHold())


def test_non_positive_close_is_rejected():
    with pytest.raises(BacktestError):
        run_backtest(series_of([1, 0, 2]), BuyAndHold())


def test_sma_rejects_bad_windows():
    with pytest.raises(BacktestError):
        SmaCross(fast=5, slow=5)
