"""Monte Carlo price projection from state-conditioned 15m return bootstraps, and its evaluation on a sealed block.

A projection at bar t draws 15m log returns from the training history, keeping only returns that began in the same
signal state as bar t, then compounds them into price paths. The state is held fixed for the whole projection. That is
a snapshot assumption: it ignores state changes inside the horizon.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from forex.research import features as F
from forex.research import metrics as K

TAUS = np.array([0.1, 0.5, 0.9])
HORIZONS = F.HORIZON_BARS  # {"15m": 1, "1h": 4, "4h": 16, "1d": 96}
NAMES = {v: k for k, v in HORIZONS.items()}
H_MAX = max(HORIZONS.values())


def bar_returns(close: pd.Series) -> pd.Series:
    r = np.log(close / close.shift(1))
    contiguous = close.index.to_series().diff() == pd.Timedelta(minutes=F.BAR_MIN)
    return r.where(contiguous)


def build_pools(
    close: pd.Series, state: pd.Series, train_mask: pd.Series, min_pool: int
):
    """Return (pool per state, unconditioned pool, states that fell back to the unconditioned pool)."""
    rv = bar_returns(close).to_numpy()
    ok = ~np.isnan(rv) & train_mask.to_numpy()
    prev = state.shift(1).to_numpy()  # state known at the start of each move
    pool_all = rv[ok]
    pools, fallback = {}, []
    for s in range(9):
        p = rv[ok & (prev == s)]
        if len(p) < min_pool:
            fallback.append(s)
            p = pool_all
        pools[s] = p
    return pools, pool_all, fallback


def simulate(
    pool: np.ndarray, n_paths: int, horizon: int, rng: np.random.Generator
) -> np.ndarray:
    """Cumulative log-return paths, shape (n_paths, horizon)."""
    draws = pool[rng.integers(0, len(pool), size=(n_paths, horizon))]
    return np.cumsum(draws, axis=1)


def base_rates(close: pd.Series, train_mask: pd.Series) -> dict:
    tm = train_mask.to_numpy()
    out = {}
    for h in HORIZONS.values():
        ret = F.forward_log_return(close, h).to_numpy()
        m = ~np.isnan(ret) & (ret != 0) & tm
        out[h] = float((ret[m] > 0).mean())
    return out


def pinball(yv: np.ndarray, Q: np.ndarray) -> float:
    e = yv[:, None] - Q
    return float(np.mean(np.maximum(TAUS * e, (TAUS - 1) * e)))


def evaluate(close: pd.Series, state: pd.Series, cfg: dict):
    """Project from every stride-th bar in the sealed block, using only training data, and score against the future."""
    ts = pd.Timestamp(cfg["test_start"], tz="UTC")
    te = pd.Timestamp(cfg["test_end"], tz="UTC")
    purge = pd.Timedelta(minutes=F.BAR_MIN * cfg["purge_bars"])
    idx = close.index
    train_mask = pd.Series(idx < ts - purge, index=idx)
    pools, pool_all, fallback = build_pools(close, state, train_mask, cfg["min_pool"])
    base = base_rates(close, train_mask)
    hs = list(HORIZONS.values())
    rng = np.random.default_rng(cfg["seed"])

    c = close.to_numpy(dtype=float)
    lc = np.log(c)
    st = state.to_numpy()
    pos = np.where((idx >= ts) & (idx < te))[0]
    pos = pos[pos + H_MAX < len(c)]
    end_idx = idx[pos + H_MAX]
    keep = (end_idx - idx[pos] == pd.Timedelta(minutes=F.BAR_MIN * H_MAX)) & (
        end_idx < te
    )
    pos = pos[keep][:: cfg["origin_stride"]]
    n = len(pos)
    if n == 0:
        raise ValueError("no projection origins inside the test block")

    y = np.zeros((n, len(hs)))
    pm = np.zeros((n, len(hs)))
    qc = np.zeros((n, len(hs), 3))
    qu = np.zeros((n, len(hs), 3))
    samples = []
    every = max(1, n // cfg["samples"])
    for k, p in enumerate(pos):
        cc = simulate(pools[int(st[p])], cfg["n_paths"], H_MAX, rng)
        cu = simulate(pool_all, cfg["n_paths"], H_MAX, rng)
        for j, h in enumerate(hs):
            x = cc[:, h - 1]
            qc[k, j] = np.quantile(x, TAUS)
            pm[k, j] = (x > 0).mean()
            qu[k, j] = np.quantile(cu[:, h - 1], TAUS)
            y[k, j] = lc[p + h] - lc[p]
        if k % every == 0 and len(samples) < cfg["samples"]:
            samples.append(
                {
                    "time": str(idx[p]),
                    "state": int(st[p]),
                    "price": float(c[p]),
                    "hist": c[max(0, p - H_MAX) : p + 1].tolist(),
                    "fan": np.quantile(cc, TAUS, axis=0).tolist(),
                    "real": (lc[p + 1 : p + H_MAX + 1] - lc[p]).tolist(),
                }
            )

    horizons = {}
    for j, h in enumerate(hs):
        m = y[:, j] != 0
        yv = y[m, j]
        yy = (yv > 0).astype(int)
        p_m = np.clip(pm[m, j], 1e-6, 1 - 1e-6)
        p_b = np.full(yy.shape, base[h])
        p_r = np.full(yy.shape, 0.5)
        d = {
            "brier_model": K.brier(p_m, yy),
            "brier_base": K.brier(p_b, yy),
            "brier_random": K.brier(p_r, yy),
            "logloss_model": K.logloss(p_m, yy),
            "logloss_base": K.logloss(p_b, yy),
            "logloss_random": K.logloss(p_r, yy),
        }
        iv = {
            "coverage80_model": float(
                ((yv >= qc[m, j, 0]) & (yv <= qc[m, j, 2])).mean()
            ),
            "coverage80_base": float(
                ((yv >= qu[m, j, 0]) & (yv <= qu[m, j, 2])).mean()
            ),
            "pinball_model": pinball(yv, qc[m, j]),
            "pinball_base": pinball(yv, qu[m, j]),
        }
        beats = (
            d["brier_model"] < d["brier_base"]
            and d["brier_model"] < d["brier_random"]
            and d["logloss_model"] < d["logloss_base"]
            and d["logloss_model"] < d["logloss_random"]
        )
        horizons[NAMES[h]] = {
            "n": int(m.sum()),
            "base_rate": base[h],
            "direction": {k2: float(v) for k2, v in d.items()},
            "interval": iv,
            "beats_both_baselines": bool(beats),
        }

    res = {
        "run": cfg["run"],
        "test": [str(ts), str(te)],
        "n_origins": n,
        "horizons": horizons,
        "fallback_states": fallback,
    }
    tm = train_mask.to_numpy()
    meta = {
        "train_rows": int(tm.sum()),
        "train_from": str(idx[tm][0]),
        "train_to": str(idx[tm][-1]),
        "pool_sizes": {int(s): int(len(v)) for s, v in pools.items()},
        "stride": cfg["origin_stride"],
        "n_paths": cfg["n_paths"],
        "seed": cfg["seed"],
        "min_pool": cfg["min_pool"],
    }
    return res, samples, meta


def project_latest(close: pd.Series, state: pd.Series, cfg: dict) -> dict:
    """Forward fan from the newest bar, using all available history. Not scored; calibration is what the ledger tests."""
    train_mask = pd.Series(True, index=close.index)
    pools, pool_all, fallback = build_pools(close, state, train_mask, cfg["min_pool"])
    s = int(state.iloc[-1])
    rng = np.random.default_rng(cfg["seed"])
    cc = simulate(pools[s], cfg["n_paths"], H_MAX, rng)
    cu = simulate(pool_all, cfg["n_paths"], H_MAX, rng)
    return {
        "as_of": str(close.index[-1]),
        "price": float(close.iloc[-1]),
        "state": s,
        "state_fallback": s in fallback,
        "pool_size": int(len(pools[s])),
        "fan": np.quantile(cc, TAUS, axis=0).tolist(),
        "fan_uncond": np.quantile(cu, TAUS, axis=0).tolist(),
        "p_up": {NAMES[h]: float((cc[:, h - 1] > 0).mean()) for h in HORIZONS.values()},
        "p_up_uncond": {
            NAMES[h]: float((cu[:, h - 1] > 0).mean()) for h in HORIZONS.values()
        },
    }
