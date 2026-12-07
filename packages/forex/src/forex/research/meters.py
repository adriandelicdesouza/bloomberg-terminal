"""Success meters (per condition) and the confluence combiner."""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression


def success_meters(X: pd.DataFrame, y: pd.Series, prior: float = 2.0) -> list[dict]:
    """P(up | condition true) and P(up | condition false), smoothed toward the base rate."""
    base = float(y.mean())
    rows = []
    for c in X.columns:
        on = X[c] == 1.0
        n1, n0 = int(on.sum()), int((~on).sum())
        p1 = (float(y[on].sum()) + prior * base) / (n1 + prior)
        p0 = (float(y[~on].sum()) + prior * base) / (n0 + prior)
        rows.append(
            {
                "condition": c,
                "n_true": n1,
                "p_up_true": p1,
                "n_false": n0,
                "p_up_false": p0,
                "edge": p1 - p0,
            }
        )
    return rows


class Confluence:
    """Logistic combination of the binary conditions into one calibrated P(up)."""

    def __init__(self, C: float = 1.0):
        self.model = LogisticRegression(C=C, max_iter=2000)

    def fit(self, X: pd.DataFrame, y: pd.Series) -> Confluence:
        self.model.fit(X.values, y.values)
        return self

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        return np.clip(self.model.predict_proba(X.values)[:, 1], 1e-6, 1 - 1e-6)
