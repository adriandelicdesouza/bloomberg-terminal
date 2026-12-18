"""Regime labels and regime-conditioned mixes (spec 04).

Labels use only data up to each date (causality rule). Two methods:

* ``kmeans``: scikit-learn KMeans (D51) on standardised attributes.
* ``hmm``: Gaussian hidden Markov model (hmmlearn; approved 2026-12-18, in O15).

The model is fitted once on the first ``fit_end`` rows. Rows after that are labelled
out of sample, one row at a time, using only rows up to that date. Labels are ordered
by the first attribute (VIX level), so regime 0 is the calmest and the highest number is
the most stressed. Only float64 numpy is used: these are classes, not money.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal

import numpy as np

from portfolio.statistics import mean, sample_stdev

PERIODS = 252
DEFAULT_REGIMES = 3
MIN_REGIME_PERIODS = 60  # below this a regime shows as unavailable, never guessed


class RegimeError(ValueError):
    pass


@dataclass(frozen=True)
class RegimeTable:
    regime: int
    best_mix: str | None
    out_of_sample_sharpe: Decimal | None
    periods: int
    note: str


def _standardise(x: np.ndarray, fit_rows: int) -> np.ndarray:
    mu = x[:fit_rows].mean(axis=0)
    sd = x[:fit_rows].std(axis=0)
    sd = np.where(sd == 0, 1.0, sd)
    return (x - mu) / sd


def label_regimes(
    features: Sequence[Sequence[float]],
    fit_end: int,
    k: int = DEFAULT_REGIMES,
    method: str = "kmeans",
    seed: int = 0,
) -> list[int | None]:
    """Label each row causally. Rows before ``fit_end`` get None (no model yet)."""
    x = np.asarray(features, dtype=float)
    if x.ndim != 2 or x.shape[0] == 0:
        raise RegimeError("features must be a non-empty 2-D table")
    if fit_end < max(2 * k, 10) or fit_end > x.shape[0]:
        raise RegimeError("fit window too short or past the data")
    if not np.all(np.isfinite(x)):
        raise RegimeError("features must be finite; drop or fill upstream, not here")
    z = _standardise(x, fit_end)
    out: list[int | None] = [None] * x.shape[0]

    if method == "kmeans":
        from sklearn.cluster import KMeans

        model = KMeans(n_clusters=k, n_init=10, random_state=seed).fit(z[:fit_end])
        raw_centres = model.cluster_centers_[:, 0]
        order = np.argsort(raw_centres)
        rank = {int(c): r for r, c in enumerate(order)}
        for t in range(fit_end, x.shape[0]):
            out[t] = rank[int(model.predict(z[t : t + 1])[0])]
        return out

    if method == "hmm":
        from hmmlearn.hmm import GaussianHMM

        model = GaussianHMM(
            n_components=k, covariance_type="diag", n_iter=200, random_state=seed
        ).fit(z[:fit_end])
        means = model.means_[:, 0]
        order = np.argsort(means)
        rank = {int(c): r for r, c in enumerate(order)}
        # Filtered posterior at row t uses rows 0..t only. The last row of
        # predict_proba on a prefix equals the filtered (causal) posterior.
        for t in range(fit_end, x.shape[0]):
            post = model.predict_proba(z[: t + 1])[-1]
            out[t] = rank[int(np.argmax(post))]
        return out

    raise RegimeError(f"unknown method {method!r}")


def best_mix_by_regime(
    labels: Sequence[int | None],
    mix_returns: Mapping[str, Sequence[Decimal]],
    min_periods: int = MIN_REGIME_PERIODS,
) -> list[RegimeTable]:
    """Per regime: pick the best mix on its earlier periods, score it on later ones.

    ``mix_returns`` holds daily returns per mix, aligned with ``labels``. Within
    each regime the first half selects the mix and the second half scores it.
    A regime with too few periods is reported as unavailable.
    """
    n = len(labels)
    if any(len(v) != n for v in mix_returns.values()):
        raise RegimeError("mix returns must align with labels")
    regimes = sorted({lab for lab in labels if lab is not None})
    tables: list[RegimeTable] = []
    for reg in regimes:
        idx = [i for i, lab in enumerate(labels) if lab == reg]
        if len(idx) < min_periods:
            tables.append(RegimeTable(reg, None, None, len(idx), "too few periods"))
            continue
        half = len(idx) // 2
        select, score = idx[:half], idx[half:]
        best, best_s = None, None
        for mix, rets in mix_returns.items():
            s = _sharpe([rets[i] for i in select])
            if s is not None and (best_s is None or s > best_s):
                best, best_s = mix, s
        if best is None:
            tables.append(RegimeTable(reg, None, None, len(idx), "no selectable mix"))
            continue
        oos = _sharpe([mix_returns[best][i] for i in score])
        tables.append(RegimeTable(reg, best, oos, len(score), "out of sample"))
    return tables


def _sharpe(xs: Sequence[Decimal]) -> Decimal | None:
    if len(xs) < 2:
        return None
    sd = sample_stdev(list(xs))
    if sd == 0:
        return None
    return mean(list(xs)) / sd * Decimal(PERIODS).sqrt()
