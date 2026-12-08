"""Convex hull of model output points (issue #16).

Approximation notice: for two or more outputs, the polytope is NOT an exact
description of the set of attainable outputs. It is the convex hull of the
finite point set supplied by the caller, and that point set is what is
approximated:

* The points are evaluations of the model at sampled, grid, corner or
  support-direction inputs. The set of attainable outputs (the image of the
  input region) is generally larger than these samples, so the hull can miss
  attainable outputs. Points outside the hull are not proven unattainable.
* The image of an input box is generally not convex, so its convex hull can
  contain outputs that no input produces. A point inside the hull is not
  guaranteed to be attainable.
* Corner images are exact bounds for each single output when the model is
  monotone in each input, but their hull is not the image of the box. Using
  only the 2**n corners of a box for two outputs can miss many image points.
* Every vertex is an actual model output, so vertices are attained. Volume,
  facet equations and ``contains`` describe the approximating hull only.
* ``bounds`` gives per-output min and max over the supplied points. These
  are not guaranteed to equal the true range of each output.

Because every point is an attained output, the hull lies inside the convex hull
of the attainable outputs. It is therefore an inner approximation of that set, and
it is not guaranteed to cover all attainable outputs. Report the sampling design
alongside any result. See ``tests/test_hull_guarantee.py``.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.spatial import ConvexHull, QhullError


@dataclass(frozen=True)
class OutputPolytope:
    """The convex polytope spanned by model outputs over a parameter region."""

    points: np.ndarray
    vertices: np.ndarray
    equations: np.ndarray
    volume: float
    output_names: tuple[str, ...]

    @property
    def dimensions(self) -> int:
        """Return the number of outputs (dimensions of the polytope)."""
        return self.points.shape[1]

    def bounds(self) -> np.ndarray:
        """Return (min, max) of each output across the polytope, shape (M, 2)."""
        return np.column_stack((self.vertices.min(axis=0), self.vertices.max(axis=0)))

    def contains(self, point: np.ndarray, tolerance: float = 1e-9) -> bool:
        """Return True if the output point lies inside or on the polytope."""
        point = np.asarray(point, dtype=float)

        if point.shape != (self.dimensions,):
            raise ValueError("point must have one value per output")

        # Each facet row is (normal, offset) with normal . x + offset <= 0 inside.
        values = self.equations[:, :-1] @ point + self.equations[:, -1]

        return bool(np.all(values <= tolerance))


def output_polytope(
    outputs: np.ndarray,
    output_names: tuple[str, ...] | None = None,
) -> OutputPolytope:
    """Build the convex hull of model output points (requires 2 or more outputs).

    This is the hull of the supplied points only, not the exact image of the
    input region; see the module docstring for what is approximated.
    """
    points = np.asarray(outputs, dtype=float)

    if points.ndim != 2:
        raise ValueError("outputs must be a 2D array")

    count, dimensions = points.shape

    if dimensions < 2:
        raise ValueError(
            "an output polytope needs at least 2 outputs; use the min and max for one output"
        )

    if not np.all(np.isfinite(points)):
        raise ValueError("outputs must be finite")

    if count < dimensions + 1:
        raise ValueError(f"need at least {dimensions + 1} output points for {dimensions} outputs")

    if output_names is None:
        names = tuple(f"output_{index}" for index in range(dimensions))
    else:
        names = tuple(output_names)

        if len(names) != dimensions or len(set(names)) != dimensions:
            raise ValueError("output_names must be unique and match the number of outputs")

    rank = int(np.linalg.matrix_rank(points - points.mean(axis=0)))
    if rank < dimensions:
        raise ValueError(
            f"outputs are linearly dependent: they span {rank} of {dimensions} dimensions "
            "(one output may be a linear function of another, e.g. a per-share price derived from "
            "enterprise value)"
        )

    try:
        hull = ConvexHull(points)
    except QhullError as error:
        raise ValueError(
            "outputs do not span a full-dimensional polytope (points are degenerate)"
        ) from error

    return OutputPolytope(
        points=points,
        vertices=points[hull.vertices],
        equations=hull.equations.copy(),
        volume=float(hull.volume),
        output_names=names,
    )
