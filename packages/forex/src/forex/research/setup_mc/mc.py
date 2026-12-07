"""Monte Carlo for luck and variance.

bootstrap: resample the scored trades with replacement, giving the spread of total return and max drawdown.
luck_null: place the same number of trades at random bars, with the same long/short count and the same holding
periods, and see how often random placement matches the actual mean trade return.
"""

from __future__ import annotations

import numpy as np

QS = [0.05, 0.5, 0.95]


def summary(rets) -> dict:
    r = np.asarray(rets, dtype=float)
    if len(r) == 0:
        return {"n": 0}
    eq = np.cumsum(r)
    return {
        "n": int(len(r)),
        "total": float(r.sum()),
        "mean": float(r.mean()),
        "hit": float((r > 0).mean()),
        "max_dd": float((np.maximum.accumulate(eq) - eq).max()),
    }


def bootstrap(rets, sims: int, rng: np.random.Generator):
    r = np.asarray(rets, dtype=float)
    R = r[rng.integers(0, len(r), size=(sims, len(r)))]
    total = R.sum(axis=1)
    eq = np.cumsum(R, axis=1)
    dd = (np.maximum.accumulate(eq, axis=1) - eq).max(axis=1)
    out = {
        "sims": sims,
        "total_q": [float(v) for v in np.quantile(total, QS)],
        "max_dd_q": [float(v) for v in np.quantile(dd, QS)],
        "p_total_positive": float((total > 0).mean()),
    }
    return out, total


def luck_null(
    rets, dirs, holds, lc, eligible, cost: float, sims: int, rng: np.random.Generator
) -> dict:
    k = len(rets)
    actual = float(np.mean(rets))
    dirs = np.asarray(dirs, dtype=float)
    holds = np.asarray(holds, dtype=int)
    E = eligible[rng.integers(0, len(eligible), size=(sims, k))]
    D = np.stack([rng.permutation(dirs) for _ in range(sims)])
    H = np.stack([rng.permutation(holds) for _ in range(sims)])
    R = D * (lc[E + H] - lc[E]) - cost
    means = R.mean(axis=1)
    return {
        "sims": sims,
        "actual_mean": actual,
        "null_mean_q": [float(v) for v in np.quantile(means, QS)],
        "p_actual_at_least_null": float((means >= actual).mean()),
    }
