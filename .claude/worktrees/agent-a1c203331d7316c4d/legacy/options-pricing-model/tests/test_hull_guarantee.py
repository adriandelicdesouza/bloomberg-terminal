"""Issue #16: corner images are exact bounds for one output, but their hull is not the image of the
box."""

import itertools

import numpy as np
import pytest
from scipy.spatial import ConvexHull, Delaunay

from nd_geometry.output_polytope import output_polytope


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


# Issue #38: the tests above build their own hull. The tests below import and call the real
# nd_geometry.output_polytope module on the same toy model, so its own behaviour is checked.


def _toy_corners():
    return np.array([_model(a, b) for a, b in itertools.product((1.0, 2.0), repeat=2)])


def test_output_polytope_is_the_convex_hull_of_the_supplied_corners():
    corners = _toy_corners()
    poly = output_polytope(corners, output_names=("y1", "y2"))
    assert poly.dimensions == 2
    assert poly.output_names == ("y1", "y2")
    assert poly.volume == pytest.approx(ConvexHull(corners).volume)
    # Every vertex is one of the supplied outputs (an attained value).
    for vertex in poly.vertices:
        assert any(np.allclose(vertex, c) for c in corners)
    # bounds() gives per-output (min, max) of the vertices.
    lo_hi = poly.bounds()
    assert lo_hi[0].tolist() == pytest.approx([corners[:, 0].min(), corners[:, 0].max()])
    assert lo_hi[1].tolist() == pytest.approx([corners[:, 1].min(), corners[:, 1].max()])


def test_output_polytope_contains_every_supplied_point():
    corners = _toy_corners()
    poly = output_polytope(corners)
    assert all(poly.contains(c) for c in corners)
    assert poly.contains(corners.mean(axis=0))


def test_output_polytope_corner_hull_misses_image_points_through_the_real_module():
    # The issue #16 finding, checked with output_polytope.contains rather than a local Delaunay.
    poly = output_polytope(_toy_corners())
    rng = np.random.default_rng(0)
    samples = _model(rng.uniform(1, 2, 3000), rng.uniform(1, 2, 3000))
    outside = sum(not poly.contains(point) for point in samples)
    assert outside > 100


def test_output_polytope_rejects_one_output_and_linearly_dependent_outputs():
    with pytest.raises(ValueError, match="at least 2 outputs"):
        output_polytope(np.array([[1.0], [2.0], [3.0]]))
    with pytest.raises(ValueError, match="linearly dependent"):
        output_polytope(np.array([[1.0, 2.0], [2.0, 4.0], [3.0, 6.0]]))
