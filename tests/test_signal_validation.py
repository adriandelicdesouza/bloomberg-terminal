"""Signal validation over 5/10/20 trading days, out of sample, with costs. Synthetic data only."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pytest

from options_platform.signals.validation import DailyCloses, score_signal

START = date(2025, 1, 1)


def _series(ticker: str, closes: list[float]) -> DailyCloses:
    dates = tuple(START + timedelta(days=k) for k in range(len(closes)))
    return DailyCloses(ticker, dates, tuple(closes))


def _random_walk(ticker: str, n: int, seed: int, drift: float = 0.0005) -> DailyCloses:
    rng = np.random.default_rng(seed)
    steps = rng.normal(drift, 0.01, size=n)
    return _series(ticker, list(100 * np.exp(np.cumsum(steps))))


def _foresight(series: DailyCloses, horizon: int) -> dict[date, float]:
    """Sign of the realised horizon-day forward return: an oracle, used to check the scorer."""
    return {
        series.dates[i]: series.closes[i + horizon] - series.closes[i]
        for i in range(len(series.dates) - horizon)
    }


def test_hand_built_series_gives_exact_returns():
    series = _series("AAA", [100.0, 101.0, 102.0, 103.0, 104.0, 110.0])
    long_only = score_signal([series], {"AAA": {START: 1.0}}, oos_start=START,
                             horizons=(5,), cost_bps=10)[5]
    short_only = score_signal([series], {"AAA": {START: -1.0}}, oos_start=START,
                              horizons=(5,), cost_bps=10)[5]
    assert long_only.n_trades == 1
    assert long_only.mean_return == pytest.approx(0.10)
    assert long_only.cost_adjusted_return == pytest.approx(0.10 - 0.002)
    assert long_only.hit_rate == 1.0
    assert short_only.mean_return == pytest.approx(-0.10)
    assert short_only.hit_rate == 0.0
    assert short_only.cost_adjusted_return == pytest.approx(-0.10 - 0.002)


def test_foresight_signal_hits_every_trade_at_each_horizon():
    series = _random_walk("AAA", 400, seed=1)
    for h in (5, 10, 20):
        result = score_signal([series], {"AAA": _foresight(series, h)}, oos_start=START,
                              horizons=(h,), cost_bps=0)[h]
        assert result.n_trades > 0
        assert result.hit_rate == 1.0
        assert result.mean_return > 0


def test_random_signal_hit_rate_is_near_one_half():
    tickers = [_random_walk("AAA", 4000, seed=2), _random_walk("BBB", 4000, seed=3)]
    rng = np.random.default_rng(4)
    signals = {
        s.ticker: {d: float(rng.choice([-1.0, 1.0])) for d in s.dates} for s in tickers
    }
    result = score_signal(tickers, signals, oos_start=START, horizons=(5,), cost_bps=0)[5]
    assert result.n_trades > 500
    assert 0.42 < result.hit_rate < 0.58


def test_costs_reduce_return_by_exactly_the_round_trip():
    series = _random_walk("AAA", 300, seed=5)
    signal = {"AAA": _foresight(series, 10)}
    free = score_signal([series], signal, oos_start=START, horizons=(10,), cost_bps=0)[10]
    costly = score_signal([series], signal, oos_start=START, horizons=(10,), cost_bps=25)[10]
    assert free.cost_adjusted_return == pytest.approx(free.mean_return)
    assert costly.mean_return == pytest.approx(free.mean_return)
    assert costly.round_trip_cost == pytest.approx(50 / 10_000)
    assert free.cost_adjusted_return - costly.cost_adjusted_return == pytest.approx(50 / 10_000)


def test_out_of_sample_window_ignores_signals_before_the_split():
    series = _random_walk("AAA", 300, seed=6)
    split = series.dates[150]
    honest = {"AAA": _foresight(series, 5)}
    # Garbage before the split must not change anything scored after it.
    polluted = {"AAA": {**{d: -v for d, v in honest["AAA"].items() if d < split},
                        **{d: v for d, v in honest["AAA"].items() if d >= split}}}
    a = score_signal([series], honest, oos_start=split, horizons=(5,), cost_bps=0)[5]
    b = score_signal([series], polluted, oos_start=split, horizons=(5,), cost_bps=0)[5]
    assert a == b
    assert a.n_trades == len(range(150, len(series.dates) - 5, 5))


def test_flat_signal_is_never_traded():
    series = _random_walk("AAA", 100, seed=7)
    zeros = {d: 0.0 for d in series.dates}
    result = score_signal([series], {"AAA": zeros}, oos_start=START, horizons=(5,))[5]
    assert result.n_trades == 0
    assert result.hit_rate is None
    assert result.mean_return is None
    assert result.cost_adjusted_return is None


def test_default_horizons_and_rejects_bad_input():
    series = _random_walk("AAA", 200, seed=8)
    results = score_signal([series], {"AAA": _foresight(series, 5)}, oos_start=START)
    assert set(results) == {5, 10, 20}
    with pytest.raises(ValueError):
        DailyCloses("BAD", (START, START), (1.0, 2.0))
    with pytest.raises(ValueError):
        DailyCloses("BAD", (START,), (0.0,))
    with pytest.raises(KeyError):
        score_signal([series], {"ZZZ": {}}, oos_start=START)
