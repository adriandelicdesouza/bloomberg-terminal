from __future__ import annotations

import numpy as np

EPS = 1e-6


def brier(p, y) -> float:
    return float(np.mean((np.asarray(p) - np.asarray(y)) ** 2))


def logloss(p, y) -> float:
    p = np.clip(np.asarray(p, dtype=float), EPS, 1 - EPS)
    y = np.asarray(y, dtype=float)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def reliability(p, y, bins: int = 10) -> tuple[list[dict], float]:
    p, y = np.asarray(p, dtype=float), np.asarray(y, dtype=float)
    idx = np.clip((p * bins).astype(int), 0, bins - 1)
    rows, ece = [], 0.0
    for b in range(bins):
        m = idx == b
        if not m.any():
            continue
        rows.append(
            {
                "bin": b,
                "n": int(m.sum()),
                "mean_p": float(p[m].mean()),
                "freq": float(y[m].mean()),
            }
        )
        ece += m.mean() * abs(p[m].mean() - y[m].mean())
    return rows, float(ece)
