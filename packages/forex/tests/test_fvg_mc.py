import numpy as np
import pandas as pd
import pytest
from forex.research import ledger as L
from forex.research.fvg_mc import mc as M
from forex.research.fvg_mc import signals as S


def frame(close, hi_pad=0.1, lo_pad=0.1, periods=None):
    close = np.asarray(close, dtype=float)
    idx = pd.date_range("2024-01-01", periods=len(close), freq="15min", tz="UTC")
    return pd.DataFrame(
        {"open": close, "high": close + hi_pad, "low": close - lo_pad, "close": close},
        index=idx,
    )


def test_bullish_fvg_detected_then_filled():
    df = frame([10.0] * 30)
    df.iloc[23, df.columns.get_loc("high")] = 10.0  # bottom of the coming gap
    df.iloc[25, df.columns.get_loc("low")] = 10.5  # gap: 10.0 .. 10.5
    df.iloc[25, df.columns.get_loc("high")] = 10.7
    df.iloc[26, df.columns.get_loc("low")] = 9.9  # wick back into the gap fills it
    fv = S.fvg_state(df, min_atr=0.25, lookback=96, atr_len=14)
    assert fv.iloc[25] == 1
    assert fv.iloc[26] == 0


def test_state_is_causal():
    rng = np.random.default_rng(1)
    close = 10 + np.cumsum(rng.normal(0, 0.01, 400))
    df = frame(close, 0.02, 0.02)
    full = S.state(df)
    part = S.state(df.iloc[:250])
    assert (full.iloc[:250].to_numpy() == part.to_numpy()).all()


def test_projection_quantiles_ordered_and_probabilities_valid():
    rng = np.random.default_rng(2)
    idx = pd.date_range("2024-01-01", periods=6000, freq="15min", tz="UTC")
    close = pd.Series(1.1 + np.cumsum(rng.normal(0, 1e-4, 6000)), index=idx)
    state = pd.Series(rng.integers(0, 9, 6000), index=idx)
    out = M.project_latest(close, state, {"min_pool": 200, "n_paths": 500, "seed": 3})
    fan = np.array(out["fan"])
    assert (np.diff(fan, axis=0) >= 0).all()
    assert all(0.0 <= v <= 1.0 for v in out["p_up"].values())


def test_evaluate_smoke_on_synthetic_block():
    rng = np.random.default_rng(4)
    idx = pd.date_range("2024-01-01", periods=60 * 96, freq="15min", tz="UTC")
    close = pd.Series(1.1 + np.cumsum(rng.normal(0, 1e-4, len(idx))), index=idx)
    state = S.state(frame(close.to_numpy(), 1e-4, 1e-4))
    state.index = idx
    cfg = {
        "name": "t",
        "run": 99,
        "test_start": "2024-02-10",
        "test_end": "2024-02-28",
        "purge_bars": 96,
        "min_pool": 50,
        "n_paths": 200,
        "origin_stride": 20,
        "samples": 2,
        "seed": 1,
    }
    res, samples, meta = M.evaluate(close, state, cfg)
    assert set(res["horizons"]) == {"15m", "1h", "4h", "1d"}
    for h in res["horizons"].values():
        assert 0.0 <= h["interval"]["coverage80_model"] <= 1.0
    assert len(samples) == 2


def test_unfrozen_config_cannot_score(tmp_path):
    with pytest.raises(L.LedgerError):
        L.assert_can_score({"name": "x-test", "run": 21}, 21, tmp_path / "l.jsonl")
