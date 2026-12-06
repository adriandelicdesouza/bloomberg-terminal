"""Expiry payoff, profit and breakeven prices for single-leg and multi-leg option positions.

Conventions (kept deliberately simple; see the limits listed below):

* Premiums and payoffs are per share. ``Leg.premium`` is the price paid per share for a long leg and
  the price received per share for a short leg. Nothing is scaled by a contract multiplier here;
  callers that need a 100-share contract multiply the result themselves.
* ``intrinsic_payoff`` is the expiry value before premiums: the sum of quantity * side * max(S-K, 0)
  over calls and quantity * side * max(K-S, 0) over puts.
* ``profit`` is the expiry payoff net of premiums: the sum of quantity * side * (intrinsic -
  premium), per share.
* ``breakevens`` returns the prices at which ``profit`` is zero. Profit is piecewise linear with
  kinks only at strikes, so the roots are exact: found between strikes by linear interpolation, and
  beyond the outermost strikes by extrapolating the terminal slopes.

Limits: European-style expiry only (no early exercise or assignment; American early exercise
is a pricing question for ``options_platform.pricing``, not a payoff question), no dividends, no
financing or transaction costs, no stock legs, and no margin or capital requirement. The contract
multiplier is not applied here; see ``OptionContract.contract_multiplier`` (provenance
``convention`` by default, ``unknown`` when a source gives no number) (#43, #44).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np
from numpy.typing import ArrayLike, NDArray

OptionKind = Literal["call", "put"]

_TOL = 1e-12


@dataclass(frozen=True)
class Leg:
    """One option position: ``side`` is +1 (long) or -1 (short); ``quantity`` counts options."""

    kind: OptionKind
    strike: float
    side: int
    premium: float = 0.0
    quantity: int = 1

    def __post_init__(self) -> None:
        if self.kind not in ("call", "put"):
            raise ValueError(f"kind must be 'call' or 'put', got {self.kind!r}")
        if not self.strike > 0:
            raise ValueError(f"strike must be positive, got {self.strike}")
        if self.side not in (1, -1):
            raise ValueError(f"side must be +1 (long) or -1 (short), got {self.side}")
        if not self.premium >= 0:
            raise ValueError(f"premium must be non-negative per share, got {self.premium}")
        if (
            isinstance(self.quantity, bool)
            or not isinstance(self.quantity, int)
            or self.quantity < 1
        ):
            raise ValueError(f"quantity must be a positive integer, got {self.quantity!r}")

    @property
    def weight(self) -> float:
        """Signed number of options: positive for long legs, negative for short legs."""
        return float(self.side * self.quantity)

    def intrinsic(self, prices: NDArray[np.float64]) -> NDArray[np.float64]:
        """Unsigned intrinsic value per option at each price (no side or quantity)."""
        if self.kind == "call":
            return np.maximum(prices - self.strike, 0.0)
        return np.maximum(self.strike - prices, 0.0)


def _as_grid(prices: ArrayLike) -> NDArray[np.float64]:
    grid = np.asarray(prices, dtype=float)
    if grid.ndim != 1 or grid.size == 0:
        raise ValueError("prices must be a non-empty one-dimensional grid")
    if not np.all(np.isfinite(grid)) or np.any(grid < 0):
        raise ValueError("prices must be finite and non-negative")
    return grid


def _check_legs(legs: list[Leg] | tuple[Leg, ...]) -> tuple[Leg, ...]:
    if not legs:
        raise ValueError("a position needs at least one leg")
    return tuple(legs)


def price_grid(
    legs: list[Leg] | tuple[Leg, ...], points: int = 401, pad: float = 0.5
) -> NDArray[np.float64]:
    """Evenly spaced expiry prices from 0 to ``(1 + pad)`` times the top strike, plus strikes."""
    legs = _check_legs(legs)
    if points < 2:
        raise ValueError("points must be at least 2")
    if pad < 0:
        raise ValueError("pad must be non-negative")
    top = max(leg.strike for leg in legs) * (1.0 + pad)
    grid = np.linspace(0.0, top, points)
    strikes = np.array([leg.strike for leg in legs])
    return np.unique(np.concatenate([grid, strikes]))


def intrinsic_payoff(legs: list[Leg] | tuple[Leg, ...], prices: ArrayLike) -> NDArray[np.float64]:
    """Signed expiry value of the position before premiums, evaluated at each expiry price."""
    legs = _check_legs(legs)
    grid = _as_grid(prices)
    total = np.zeros_like(grid)
    for leg in legs:
        total += leg.weight * leg.intrinsic(grid)
    return total


def profit(legs: list[Leg] | tuple[Leg, ...], prices: ArrayLike) -> NDArray[np.float64]:
    """Expiry profit net of premiums at each expiry price."""
    legs = _check_legs(legs)
    grid = _as_grid(prices)
    total = intrinsic_payoff(legs, grid)
    for leg in legs:
        total -= leg.weight * leg.premium
    return total


def dollar_profit(
    legs: list[Leg] | tuple[Leg, ...], prices: ArrayLike, multiplier: int
) -> NDArray[np.float64]:
    """Expiry profit in dollars per position: per-share profit times the contract multiplier.

    The multiplier has no default on purpose: pass the contract's own value and state where it
    came from (`OptionContract.contract_multiplier` and its provenance) (#44).
    """
    if isinstance(multiplier, bool) or int(multiplier) != multiplier or multiplier <= 0:
        raise ValueError("multiplier must be a positive integer")
    return profit(legs, prices) * int(multiplier)


def net_premium(legs: list[Leg] | tuple[Leg, ...]) -> float:
    """Net premium paid (positive) or received (negative) per share across the position."""
    legs = _check_legs(legs)
    return float(sum(leg.weight * leg.premium for leg in legs))


def breakevens(legs: list[Leg] | tuple[Leg, ...]) -> list[float]:
    """Sorted expiry prices at which ``profit`` crosses zero.

    Roots are exact for this piecewise-linear payoff. Returns an empty list when profit never
    crosses zero, e.g. when it is strictly positive or strictly negative at every expiry price.
    """
    legs = _check_legs(legs)
    strikes = np.array(sorted({leg.strike for leg in legs}))
    values = profit(legs, strikes)

    roots: list[float] = []

    # Beyond the highest strike every leg is linear: calls carry slope weight, puts are flat.
    right_slope = sum(leg.weight for leg in legs if leg.kind == "call")
    # Below the lowest strike calls are flat and puts carry slope -weight.
    left_slope = -sum(leg.weight for leg in legs if leg.kind == "put")

    # Left tail: profit(x) = values[0] + left_slope * (x - strikes[0]) for x < strikes[0].
    if abs(left_slope) > _TOL:
        x_left = strikes[0] - values[0] / left_slope
        if 0.0 <= x_left < strikes[0] - _TOL:
            roots.append(float(x_left))

    for i, value in enumerate(values):
        if abs(value) <= _TOL:
            roots.append(float(strikes[i]))
        if i + 1 < len(strikes):
            nxt = values[i + 1]
            if (value > _TOL and nxt < -_TOL) or (value < -_TOL and nxt > _TOL):
                x0, x1 = strikes[i], strikes[i + 1]
                roots.append(float(x0 + (x1 - x0) * value / (value - nxt)))

    # Right tail: profit(x) = values[-1] + right_slope * (x - strikes[-1]) for x > strikes[-1].
    if abs(right_slope) > _TOL:
        x_right = strikes[-1] - values[-1] / right_slope
        if x_right > strikes[-1] + _TOL:
            roots.append(float(x_right))

    unique: list[float] = []
    for root in sorted(roots):
        if not unique or abs(root - unique[-1]) > 1e-9:
            unique.append(root)
    return unique
