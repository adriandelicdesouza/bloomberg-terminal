import json
from pathlib import Path

import numpy as np
import pandas as pd
from forex.research.setup_mc import engine as E
from forex.research.setup_mc import mc as M

CFG = json.loads(
    Path(__file__)
    .resolve()
    .parent.parent.joinpath("config/setup_mc_stage1.json")
    .read_text()
)


def frame(seed, n=4000):
    rng = np.random.default_rng(seed)
    close = 1.1 + np.cumsum(rng.normal(0, 2e-4, n))
    op = np.r_[close[0], close[:-1]]
    idx = pd.date_range("2024-01-01", periods=n, freq="15min", tz="UTC")
    hi = np.maximum(op, close) + np.abs(rng.normal(0, 1e-4, n))
    lo = np.minimum(op, close) - np.abs(rng.normal(0, 1e-4, n))
    return pd.DataFrame({"open": op, "high": hi, "low": lo, "close": close}, index=idx)


def test_engine_is_causal():
    df = frame(1)
    full = E.run(df, CFG)["trades"]
    k = 2500
    part = E.run(df.iloc[:k], CFG)["trades"]
    done = [t for t in full if t["t_out"] < k]
    assert [(t["dir"], t["t_in"], t["t_out"]) for t in part if t["t_out"] < k] == [
        (t["dir"], t["t_in"], t["t_out"]) for t in done
    ]


def test_trades_do_not_overlap():
    trades = E.run(frame(2), CFG)["trades"]
    for a, b in zip(trades, trades[1:], strict=False):
        assert b["t_in"] >= a["t_out"]


def test_bootstrap_quantiles_ordered_and_null_p_in_range():
    rng = np.random.default_rng(3)
    rets = rng.normal(0, 1e-3, 80)
    boot, totals = M.bootstrap(rets, 500, rng)
    q = boot["total_q"]
    assert q[0] <= q[1] <= q[2]
    lc = np.cumsum(rng.normal(0, 1e-3, 3000))
    eligible = np.arange(0, 2000)
    lk = M.luck_null(
        rets,
        rng.choice([-1, 1], 80),
        rng.integers(1, 50, 80),
        lc,
        eligible,
        0.0,
        200,
        rng,
    )
    assert 0.0 <= lk["p_actual_at_least_null"] <= 1.0
