"""Cox-Ross-Rubinstein binomial tree. Prices American or European options with continuous yield
q."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from options_platform.domain import ExerciseStyle, OptionType

# Default CRR step count (issue #9). Tolerance: for European-equivalent CRR prices, the absolute
# error against BSM at this step count is at most EUROPEAN_TREE_TOLERANCE on the measured grid:
# spot 100, strikes 80/100/120, expiries 1/12, 1/2, 1, 2 years, vol 10% to 50%, rate 5%, calls and
# puts (worst measured 0.0059). The CRR error decays slowly and oscillates, so 300 steps (worst
# 0.022 on the same grid) does not meet it. The bound does not hold above about 50% vol on this
# grid (1.0 vol reaches about 0.010 at 1001 steps). It is a measured bound, not
# a guarantee for other inputs.
DEFAULT_TREE_STEPS = 1001
EUROPEAN_TREE_TOLERANCE = 0.01
# Step count of the Leisen-Reimer reference used to report the American tree error (issue #9).
REFERENCE_TREE_STEPS = 2001
# Vol floor for the tree (issue #34). When the requested vol is too small for the tree to give a
# risk-neutral probability in (0, 1) at this step count, the tree is run at this vol instead (or at
# |rate - q| * sqrt(dt) if that is larger), and the result is flagged as floored. Requests that the
# tree handles at their own vol are not changed. A floored price is the price at the floor vol,
# not at the requested vol. The floor is 1% vol: at 0.1% the tree fails at both 300 and 1001 steps.
AMERICAN_VOL_FLOOR = 0.01


@dataclass(frozen=True)
class TreeResult:
    price: float
    vol_used: float  # the vol the tree actually ran at; equals the requested vol unless floored
    floored: bool  # True when AMERICAN_VOL_FLOOR (or the rate-based minimum) replaced the vol


def _risk_neutral_prob(rate: float, q: float, vol: float, dt: float) -> float:
    up = math.exp(vol * math.sqrt(dt))
    return (math.exp((rate - q) * dt) - 1.0 / up) / (up - 1.0 / up)


def tree_vol(t: float, rate: float, q: float, vol: float, steps: int) -> tuple[float, bool]:
    """(vol the CRR tree runs at, whether the vol floor was applied) for these inputs."""
    if t <= 0:
        return vol, False
    dt = t / steps
    if 0.0 < _risk_neutral_prob(rate, q, vol, dt) < 1.0:
        return vol, False
    minimum = abs(rate - q) * math.sqrt(dt) * 1.01  # the probability needs vol > |r - q| sqrt(dt)
    return max(AMERICAN_VOL_FLOOR, minimum), True


def crr_price(
    spot: float,
    strike: float,
    t: float,
    rate: float,
    vol: float,
    option_type: OptionType,
    exercise: ExerciseStyle = ExerciseStyle.AMERICAN,
    q: float = 0.0,
    steps: int = DEFAULT_TREE_STEPS,
) -> float:
    return crr_price_detail(spot, strike, t, rate, vol, option_type, exercise, q, steps).price


def crr_price_detail(
    spot: float,
    strike: float,
    t: float,
    rate: float,
    vol: float,
    option_type: OptionType,
    exercise: ExerciseStyle = ExerciseStyle.AMERICAN,
    q: float = 0.0,
    steps: int = DEFAULT_TREE_STEPS,
) -> TreeResult:
    """CRR price plus the vol it ran at. Issue #34: a vol too small for the tree is floored, not
    rejected; see AMERICAN_VOL_FLOOR."""
    if spot <= 0 or strike <= 0 or vol <= 0:
        raise ValueError("spot, strike and vol must be positive")
    if steps < 1:
        raise ValueError("steps must be >= 1")
    if t <= 0:
        return TreeResult(_payoff(spot, strike, option_type), vol, False)

    vol_used, floored = tree_vol(t, rate, q, vol, steps)
    dt = t / steps
    up = math.exp(vol_used * math.sqrt(dt))
    prob = _risk_neutral_prob(rate, q, vol_used, dt)
    if not 0.0 < prob < 1.0:
        raise ValueError("risk-neutral probability outside (0, 1); increase steps")
    disc = math.exp(-rate * dt)

    # Terminal node prices: index j = number of up moves, 0..steps.
    j = np.arange(steps + 1)
    prices = spot * up ** (2 * j - steps)
    values = _payoff_array(prices, strike, option_type)

    for level in range(steps - 1, -1, -1):
        j = np.arange(level + 1)
        prices = spot * up ** (2 * j - level)
        values = disc * (prob * values[1:] + (1 - prob) * values[:-1])
        if exercise is ExerciseStyle.AMERICAN:
            values = np.maximum(values, _payoff_array(prices, strike, option_type))

    return TreeResult(float(values[0]), vol_used, floored)


def _peizer_pratt(z: float, n: int) -> float:
    """Peizer-Pratt inversion h(z) used by Leisen-Reimer. Maps a normal quantile to a binomial
    probability."""
    inner = (z / (n + 1.0 / 3.0 + 0.1 / (n + 1.0))) ** 2 * (n + 1.0 / 6.0)
    return 0.5 + math.copysign(1.0, z) * math.sqrt(0.25 - 0.25 * math.exp(-inner))


def leisen_reimer_price(
    spot: float,
    strike: float,
    t: float,
    rate: float,
    vol: float,
    option_type: OptionType,
    exercise: ExerciseStyle = ExerciseStyle.AMERICAN,
    q: float = 0.0,
    steps: int = 101,
) -> float:
    """Leisen-Reimer tree (issue #9): a smoothed alternative to CRR for the early-exercise premium.

    The CRR value oscillates with the step count. Leisen-Reimer places the strike on a node and
    converges monotonically in practice, so it gives a steadier premium at the same step count. It
    uses an odd step count;
    an even count is raised by one.
    """
    if spot <= 0 or strike <= 0 or vol <= 0:
        raise ValueError("spot, strike and vol must be positive")
    if t <= 0:
        return _payoff(spot, strike, option_type)
    n = steps if steps % 2 == 1 else steps + 1
    sqrt_t = vol * math.sqrt(t)
    d1 = (math.log(spot / strike) + (rate - q + 0.5 * vol * vol) * t) / sqrt_t
    d2 = d1 - sqrt_t
    p_star = _peizer_pratt(d2, n)  # probability used for the node probability
    p_prime = _peizer_pratt(d1, n)
    dt = t / n
    growth = math.exp((rate - q) * dt)
    up = growth * p_prime / p_star
    down = growth * (1.0 - p_prime) / (1.0 - p_star)
    disc = math.exp(-rate * dt)

    j = np.arange(n + 1)
    prices = spot * np.exp(j * math.log(up) + (n - j) * math.log(down))
    values = _payoff_array(prices, strike, option_type)
    for level in range(n - 1, -1, -1):
        j = np.arange(level + 1)
        prices = spot * np.exp(j * math.log(up) + (level - j) * math.log(down))
        values = disc * (p_star * values[1:] + (1 - p_star) * values[:-1])
        if exercise is ExerciseStyle.AMERICAN:
            values = np.maximum(values, _payoff_array(prices, strike, option_type))
    return float(values[0])


def _payoff(spot: float, strike: float, option_type: OptionType) -> float:
    if option_type is OptionType.CALL:
        return max(spot - strike, 0.0)
    return max(strike - spot, 0.0)


def _payoff_array(prices: np.ndarray, strike: float, option_type: OptionType) -> np.ndarray:
    if option_type is OptionType.CALL:
        return np.maximum(prices - strike, 0.0)
    return np.maximum(strike - prices, 0.0)
