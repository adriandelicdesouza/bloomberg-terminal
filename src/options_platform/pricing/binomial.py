"""Cox-Ross-Rubinstein binomial tree. Prices American or European options with continuous yield q."""

from __future__ import annotations

import math

import numpy as np

from options_platform.domain import ExerciseStyle, OptionType


def crr_price(
    spot: float,
    strike: float,
    t: float,
    rate: float,
    vol: float,
    option_type: OptionType,
    exercise: ExerciseStyle = ExerciseStyle.AMERICAN,
    q: float = 0.0,
    steps: int = 300,
) -> float:
    if spot <= 0 or strike <= 0 or vol <= 0:
        raise ValueError("spot, strike and vol must be positive")
    if steps < 1:
        raise ValueError("steps must be >= 1")
    if t <= 0:
        return _payoff(spot, strike, option_type)

    dt = t / steps
    up = math.exp(vol * math.sqrt(dt))
    down = 1.0 / up
    prob = (math.exp((rate - q) * dt) - down) / (up - down)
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

    return float(values[0])


def _peizer_pratt(z: float, n: int) -> float:
    """Peizer-Pratt inversion h(z) used by Leisen-Reimer. Maps a normal quantile to a binomial probability."""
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

    The CRR value oscillates with the step count. Leisen-Reimer places the strike on a node and converges
    monotonically in practice, so it gives a steadier premium at the same step count. It uses an odd step count;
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