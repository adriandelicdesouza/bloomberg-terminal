"""One-off EMA/SMA projection framework.

Selects an EMA/SMA configuration on a validation window, fits a logistic model on the training window,
and reports on a holdout that selection never sees. It emits a parameter spec that can compute P(up) on
the latest bars. A spec from this framework is exploratory unless it was produced under a frozen stage.

Split: train [start, val_start), validate [val_start, holdout_start), holdout [holdout_start, end).
Selection uses validation rows only. The holdout is read once, for the report.
"""

from __future__ import annotations

import hashlib
import itertools
import json

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

from . import features as F
from . import metrics as K

EMA_SETS = [(10, 30), (20, 50), (20, 50, 100)]
SMA_SETS = [(50,), (50, 200), (200,)]
C_GRID = [0.1, 1.0]
PURGE_BARS = 96


def _mask(idx, lo, hi):
    return (idx >= lo) & (idx < hi)


def _xy(close, ema, sma, h, slope_lag=5):
    X = F.conditions(close, ema, sma, slope_lag)
    ret = F.forward_log_return(close, h)
    ok = X.notna().all(axis=1) & ret.notna() & (ret != 0)
    y = (ret > 0).astype(int)
    return X, y, ok


def fit_spec(close: pd.Series, ema, sma, h: int, C: float, lo, hi, slope_lag=5) -> dict:
    X, y, ok = _xy(close, ema, sma, h, slope_lag)
    purge = pd.Timedelta(minutes=F.BAR_MIN * PURGE_BARS)
    m = ok & _mask(close.index, lo, hi - purge)
    model = LogisticRegression(C=C, max_iter=2000).fit(X[m].values, y[m].values)
    return {
        "ema_periods": list(ema),
        "sma_periods": list(sma),
        "slope_lag": slope_lag,
        "horizon_bars": h,
        "C": C,
        "intercept": float(model.intercept_[0]),
        "coef": {c: float(w) for c, w in zip(X.columns, model.coef_[0], strict=False)},
        "train": [str(lo), str(hi)],
        "n_train": int(m.sum()),
        "base_rate": float(y[m].mean()),
    }


def predict_proba(close: pd.Series, spec: dict, idx=None) -> pd.Series:
    X = F.conditions(close, spec["ema_periods"], spec["sma_periods"], spec["slope_lag"])
    z = spec["intercept"] + sum(w * X[c] for c, w in spec["coef"].items())
    p = 1 / (1 + np.exp(-z))
    return p.where(X.notna().all(axis=1))


def score(close, spec, lo, hi) -> dict:
    X, y, ok = _xy(
        close,
        spec["ema_periods"],
        spec["sma_periods"],
        spec["horizon_bars"],
        spec["slope_lag"],
    )
    p = predict_proba(close, spec)
    m = ok & _mask(
        close.index, lo, hi - pd.Timedelta(minutes=F.BAR_MIN * spec["horizon_bars"])
    )
    pm, ym = np.clip(p[m].values, 1e-6, 1 - 1e-6), y[m].values
    base = np.full_like(pm, spec["base_rate"])
    return {
        "n": int(m.sum()),
        "logloss": K.logloss(pm, ym),
        "logloss_base": K.logloss(base, ym),
        "brier": K.brier(pm, ym),
        "brier_base": K.brier(base, ym),
        "beats": bool(
            K.logloss(pm, ym) < K.logloss(base, ym)
            and K.brier(pm, ym) < K.brier(base, ym)
        ),
    }


def run(
    close: pd.Series, horizon_bars: int, train_end, holdout_start, holdout_end=None
) -> dict:
    """Select on validation, report once on holdout. Returns the chosen spec and both scores."""
    t0 = close.index.min()
    tn = (
        pd.Timestamp(train_end, tz="UTC")
        if not isinstance(train_end, pd.Timestamp)
        else train_end
    )
    hs = (
        pd.Timestamp(holdout_start, tz="UTC")
        if not isinstance(holdout_start, pd.Timestamp)
        else holdout_start
    )
    he = (
        close.index.max() + pd.Timedelta(minutes=1)
        if holdout_end is None
        else holdout_end
    )
    best = None
    for ema, sma, C in itertools.product(EMA_SETS, SMA_SETS, C_GRID):
        spec = fit_spec(close, ema, sma, horizon_bars, C, t0, tn)
        v = score(close, spec, tn, hs)  # validation window only
        if v["n"] >= 200 and (best is None or v["logloss"] < best[1]["logloss"]):
            best = (spec, v)
    if best is None:
        raise ValueError("not enough validation rows to select a configuration")
    spec, val = best
    hold = score(close, spec, hs, he)
    spec["validation"], spec["holdout"] = val, hold
    spec["selected_on"] = "validation log loss"
    spec["holdout_read"] = True
    return spec


def spec_hash(spec: dict) -> str:
    keys = {
        k: spec[k]
        for k in (
            "ema_periods",
            "sma_periods",
            "slope_lag",
            "horizon_bars",
            "C",
            "intercept",
            "coef",
        )
    }
    return hashlib.sha256(json.dumps(keys, sort_keys=True).encode()).hexdigest()[:16]


def latest_probability(close: pd.Series, spec: dict) -> dict:
    p = predict_proba(close, spec).dropna()
    return {
        "as_of": str(p.index[-1]),
        "p_up": float(p.iloc[-1]),
        "base_rate": spec["base_rate"],
        "spec": spec_hash(spec),
    }
