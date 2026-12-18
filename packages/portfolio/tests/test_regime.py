"""Regime labels: causal, ordered, and the mix split respects the minimum."""

from decimal import Decimal as D

import numpy as np
import pytest
from portfolio.regime import RegimeError, best_mix_by_regime, label_regimes
from portfolio.run_log import input_hash


def _two_state_features(n=300, seed=1):
    rng = np.random.default_rng(seed)
    calm = rng.normal(0, 0.2, size=(n // 2, 2))
    stress = rng.normal(3, 0.2, size=(n - n // 2, 2))
    return np.vstack([calm, stress]).tolist()


@pytest.mark.parametrize("method", ["kmeans", "hmm"])
def test_rows_before_fit_are_unlabelled_and_labels_are_in_range(method):
    x = _two_state_features()
    labels = label_regimes(x, fit_end=100, k=3, method=method)
    assert all(lab is None for lab in labels[:100])
    assert all(lab in {0, 1, 2} for lab in labels[100:])


@pytest.mark.parametrize("method", ["kmeans", "hmm"])
def test_regimes_are_ordered_by_first_attribute(method):
    x = _two_state_features()
    labels = label_regimes(x, fit_end=200, k=2, method=method)
    assert all(lab is None for lab in labels[:200])
    assert set(labels[200:250]) == {1}  # stress rows, fit window holds both states
    assert set(labels[250:300]) == {1}


def test_label_for_a_date_does_not_change_when_later_data_is_added():
    x = _two_state_features()
    full = label_regimes(x, fit_end=150, k=2, method="kmeans")
    shorter = label_regimes(x[:220], fit_end=150, k=2, method="kmeans")
    assert full[150:220] == shorter[150:220]


def test_rejects_bad_inputs():
    with pytest.raises(RegimeError):
        label_regimes([[1.0, 2.0]] * 5, fit_end=3, k=3)
    with pytest.raises(RegimeError):
        label_regimes([[1.0, float("nan")]] * 50, fit_end=40)


def test_best_mix_uses_earlier_half_and_scores_later_half():
    labels = [0] * 120 + [1] * 10
    good = [D("0.01") if i % 2 == 0 else D("0.00") for i in range(130)]
    bad = [D("-0.01") if i % 2 == 0 else D("0.00") for i in range(130)]
    rows = best_mix_by_regime(labels, {"good": good, "bad": bad}, min_periods=60)
    assert rows[0].regime == 0 and rows[0].best_mix == "good"
    assert rows[0].periods == 60
    assert rows[1].best_mix is None and rows[1].note == "too few periods"


def test_run_hash_is_stable_and_sensitive():
    a = input_hash({"w": {"A": D("0.5")}, "rf": D("0.02")})
    assert a == input_hash({"rf": D("0.02"), "w": {"A": D("0.5")}})
    assert a != input_hash({"w": {"A": D("0.50")}, "rf": D("0.02")})
    assert a != input_hash({"w": {"A": D("0.5")}, "rf": D("0.021")})
