import numpy as np
import pandas as pd
import pytest
from forex.research import features as F
from forex.research import ledger as L
from forex.research import walkforward as W

CFG = {
    "name": "t",
    "ema_periods": [20, 50, 100],
    "sma_periods": [50, 200],
    "slope_lag": 5,
    "horizons": ["15m", "1h", "4h", "1d"],
    "C": 1.0,
    "purge_bars": 96,
}


def grid(start="2016-01-01", end="2018-04-01"):
    idx = pd.date_range(start, end, freq="15min", tz="UTC", inclusive="left")
    return idx[idx.day_of_week < 5]


def walk(seed, trending):
    rng = np.random.default_rng(seed)
    idx = grid()
    n = len(idx)
    noise = rng.normal(0, 5e-4, n)
    if trending:
        regime = np.zeros(n)
        s, i = 1.0, 0
        while i < n:
            L_ = int(rng.integers(300, 900))
            regime[i : i + L_] = s * 1.5e-4
            s, i = -s, i + L_
        noise = noise + regime
    return pd.Series(np.round(1.1 * np.exp(np.cumsum(noise)), 5), index=idx)


def test_features_are_causal():
    close = walk(1, False)
    a = F.conditions(close)
    c2 = close.copy()
    c2.iloc[5000:] = c2.iloc[5000:] * 1.3  # alter the future
    b = F.conditions(c2)
    pd.testing.assert_frame_equal(a.iloc[:5000], b.iloc[:5000])


def test_forward_return_excludes_gaps():
    close = walk(2, False)
    r = F.forward_log_return(close, 4)
    t = pd.Series(close.index, index=close.index)
    spans = (t.shift(-4) - t) != pd.Timedelta(hours=1)
    assert r[spans].isna().all() and r[~spans].iloc[:-4].notna().all()


def test_schedule_shape():
    runs = W.schedule()
    assert len(runs) == 21 and runs[0].test_start == pd.Timestamp(
        "2016-02-01", tz="UTC"
    )
    assert runs[-1].test_end == pd.Timestamp("2026-08-01", tz="UTC")
    assert all(
        r.test_start == (runs[i - 1].test_end if i else r.test_start)
        for i, r in enumerate(runs)
    )


def test_ledger_freeze_and_spent(tmp_path):
    p = tmp_path / "l.jsonl"
    with pytest.raises(L.LedgerError):
        L.assert_can_score(CFG, 1, p)  # not frozen
    L.freeze(CFG, p)
    L.assert_can_score(CFG, 1, p)
    L.record_score(CFG, {"run": 1}, p)
    with pytest.raises(L.LedgerError):
        L.assert_can_score(CFG, 1, p)  # spent
    with pytest.raises(L.LedgerError):
        L.assert_can_score({**CFG, "C": 2.0}, 2, p)  # changed config is not frozen


def run_all(close):
    runs = W.schedule(last_test_end="2018-02-01")
    return [W.evaluate(close, r, CFG) for r in runs]


def test_random_walk_shows_no_skill():
    res = run_all(walk(3, False))
    hz = [h for r in res for h in r["horizons"].values() if "scores" in h]
    skills = [h["brier_skill_vs_base"] for h in hz]
    assert (
        float(np.mean(skills)) < 0.002
    )  # noise must never look like skill (overfitting makes it negative)
    assert sum(h["beats_both_baselines"] for h in hz) <= max(2, len(hz) // 4)


def test_trending_series_shows_skill():
    res = run_all(walk(4, True))
    hz = [r["horizons"]["1h"] for r in res[1:]]
    assert all(h["brier_skill_vs_base"] > 0 for h in hz)
    assert sum(h["beats_both_baselines"] for h in hz) >= len(hz) - 1
