import numpy as np
import pandas as pd
from forex.research import regimes as R


def series(seed=0, n=4000, drift=0.0):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2020-01-01", periods=n, freq="15min", tz="UTC")
    r = rng.normal(drift, 3e-4, n)
    return pd.Series(1.1 * np.exp(np.cumsum(r)), index=idx)


def test_regimes_are_causal():
    c = series(1)
    a = R.regimes(c)
    c2 = c.copy()
    c2.iloc[3000:] = c2.iloc[3000:] * 1.5  # change the future only
    b = R.regimes(c2)
    pd.testing.assert_frame_equal(a.iloc[:3000], b.iloc[:3000])


def test_efficiency_ratio_on_pure_trend_is_one():
    c = pd.Series(np.arange(1, 300, dtype=float))
    er = R.efficiency_ratio(c)
    assert np.isclose(er.dropna().iloc[-1], 1.0)


def test_strong_uptrend_is_tagged_trend_up():
    c = series(2, n=4000, drift=2e-4)
    tags = R.regimes(c)
    late = tags["regime"].iloc[-500:].dropna()
    assert (late == "trend_up").mean() > 0.5


def test_warmup_is_untagged():
    tags = R.regimes(series(3))
    assert tags["regime"].iloc[: R.VOL_LOOKBACK // 2].isna().all()
