"""Issue #16: corner images are exact bounds for one output, but their hull is not the image of the
box."""

import itertools

import numpy as np
from scipy.spatial import Delaunay


def _model(a, b):
    return np.stack([a * b, a + b**3], axis=-1)


def test_corner_hull_misses_image_points_for_a_monotone_two_output_model():
    # Toy model from the issue: monotone in each input on [1, 2]^2.
    corners = np.array([_model(a, b) for a, b in itertools.product((1.0, 2.0), repeat=2)])
    rng = np.random.default_rng(0)
    samples = _model(rng.uniform(1, 2, 20_000), rng.uniform(1, 2, 20_000))
    inside = Delaunay(corners).find_simplex(samples) >= 0
    outside = int((~inside).sum())
    # The issue reports about 3,685 of 20,000 outside. The exact number depends on the seed, so only
    # assert
    # that the approximation is material and visible.
    assert outside > 1_000


def test_single_output_corner_bounds_are_exact_for_monotone_model():
    corners_y1 = [a * b for a, b in itertools.product((1.0, 2.0), repeat=2)]
    rng = np.random.default_rng(1)
    y1 = rng.uniform(1, 2, 20_000) * rng.uniform(1, 2, 20_000)
    assert min(corners_y1) <= y1.min() + 1e-12 and y1.max() <= max(corners_y1) + 1e-12
