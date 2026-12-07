"""Expanding-window walk-forward: grow the training block by 6 months, test on the next sealed 6 months."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import features as F
from . import meters as M
from . import metrics as K

UTC = "UTC"


@dataclass(frozen=True)
class Run:
    run: int
    train_start: pd.Timestamp
    train_end: pd.Timestamp  # exclusive; also the test start
    test_end: pd.Timestamp  # exclusive

    @property
    def test_start(self) -> pd.Timestamp:
        return self.train_end


def schedule(
    start="2016-01-01", first_train_end="2016-02-01", last_test_end="2026-08-01"
) -> list[Run]:
    start, te, last = (
        pd.Timestamp(x, tz=UTC) for x in (start, first_train_end, last_test_end)
    )
    runs, k = [], 1
    while True:
        end = te + pd.DateOffset(months=6)
        if end > last:
            return runs
        runs.append(Run(k, start, te, end))
        te, k = end, k + 1


def evaluate(close: pd.Series, run: Run, cfg: dict) -> dict:
    """Fit once on the training block, score once on the sealed test block."""
    X = F.conditions(close, cfg["ema_periods"], cfg["sma_periods"], cfg["slope_lag"])
    purge = pd.Timedelta(minutes=F.BAR_MIN * cfg["purge_bars"])
    idx = close.index
    out = {
        "run": run.run,
        "train": [str(run.train_start), str(run.train_end)],
        "test": [str(run.test_start), str(run.test_end)],
        "horizons": {},
    }
    for name in cfg["horizons"]:
        h = F.HORIZON_BARS[name]
        ret = F.forward_log_return(close, h)
        ok = X.notna().all(axis=1) & ret.notna() & (ret != 0)
        tr = ok & (idx >= run.train_start) & (idx < run.train_end - purge)
        te = (
            ok
            & (idx >= run.test_start)
            & (idx < run.test_end - pd.Timedelta(minutes=F.BAR_MIN * h))
        )
        if tr.sum() < 200 or te.sum() < 200:
            out["horizons"][name] = {
                "skipped": f"too few rows (train={int(tr.sum())}, test={int(te.sum())})"
            }
            continue
        y = (ret > 0).astype(int)
        model = M.Confluence(cfg["C"]).fit(X[tr], y[tr])
        p = model.predict(X[te])
        yt = y[te].values
        base = float(y[tr].mean())
        sc = {
            "model": {"brier": K.brier(p, yt), "logloss": K.logloss(p, yt)},
            "base_rate": {
                "brier": K.brier(np.full_like(p, base), yt),
                "logloss": K.logloss(np.full_like(p, base), yt),
            },
            "random_walk": {
                "brier": K.brier(np.full_like(p, 0.5), yt),
                "logloss": K.logloss(np.full_like(p, 0.5), yt),
            },
        }
        beats = all(
            sc["model"][m] < sc[b][m]
            for b in ("base_rate", "random_walk")
            for m in ("brier", "logloss")
        )
        rel, ece = K.reliability(p, yt)
        out["horizons"][name] = {
            "n_train": int(tr.sum()),
            "n_test": int(te.sum()),
            "base_rate_train": base,
            "scores": sc,
            "brier_skill_vs_base": 1 - sc["model"]["brier"] / sc["base_rate"]["brier"],
            "beats_both_baselines": bool(beats),
            "ece": ece,
            "reliability": rel,
            "meters": M.success_meters(X[tr], y[tr]),
        }
    return out
