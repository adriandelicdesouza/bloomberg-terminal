"""Named option strategies, expressed as lists of ``Leg`` for ``payoff``.

Each builder takes premiums as positive per-share prices. The builder sets the direction: a long leg
pays its premium and a short leg receives it.
"""

from __future__ import annotations

from options_platform.strategies.payoff import Leg


def _require_ordered(low: float, high: float, low_name: str, high_name: str) -> None:
    if not low < high:
        raise ValueError(f"{low_name} ({low}) must be below {high_name} ({high})")


def long_call(strike: float, premium: float = 0.0, quantity: int = 1) -> list[Leg]:
    return [Leg("call", strike, +1, premium, quantity)]


def short_call(strike: float, premium: float = 0.0, quantity: int = 1) -> list[Leg]:
    return [Leg("call", strike, -1, premium, quantity)]


def long_put(strike: float, premium: float = 0.0, quantity: int = 1) -> list[Leg]:
    return [Leg("put", strike, +1, premium, quantity)]


def short_put(strike: float, premium: float = 0.0, quantity: int = 1) -> list[Leg]:
    return [Leg("put", strike, -1, premium, quantity)]


def bull_call_spread(
    low_strike: float,
    high_strike: float,
    low_premium: float,
    high_premium: float,
    quantity: int = 1,
) -> list[Leg]:
    """Buy the lower-strike call and sell the higher-strike call."""
    _require_ordered(low_strike, high_strike, "low_strike", "high_strike")
    return [
        Leg("call", low_strike, +1, low_premium, quantity),
        Leg("call", high_strike, -1, high_premium, quantity),
    ]


def bear_put_spread(
    low_strike: float,
    high_strike: float,
    low_premium: float,
    high_premium: float,
    quantity: int = 1,
) -> list[Leg]:
    """Buy the higher-strike put and sell the lower-strike put."""
    _require_ordered(low_strike, high_strike, "low_strike", "high_strike")
    return [
        Leg("put", high_strike, +1, high_premium, quantity),
        Leg("put", low_strike, -1, low_premium, quantity),
    ]


def long_straddle(
    strike: float, call_premium: float, put_premium: float, quantity: int = 1
) -> list[Leg]:
    """Buy a call and a put at the same strike."""
    return [
        Leg("call", strike, +1, call_premium, quantity),
        Leg("put", strike, +1, put_premium, quantity),
    ]


def short_straddle(
    strike: float, call_premium: float, put_premium: float, quantity: int = 1
) -> list[Leg]:
    """Sell a call and a put at the same strike."""
    return [
        Leg("call", strike, -1, call_premium, quantity),
        Leg("put", strike, -1, put_premium, quantity),
    ]


def long_strangle(
    put_strike: float,
    call_strike: float,
    put_premium: float,
    call_premium: float,
    quantity: int = 1,
) -> list[Leg]:
    """Buy an out-of-the-money put and call (put strike below call strike)."""
    _require_ordered(put_strike, call_strike, "put_strike", "call_strike")
    return [
        Leg("put", put_strike, +1, put_premium, quantity),
        Leg("call", call_strike, +1, call_premium, quantity),
    ]


def short_strangle(
    put_strike: float,
    call_strike: float,
    put_premium: float,
    call_premium: float,
    quantity: int = 1,
) -> list[Leg]:
    """Sell an out-of-the-money put and call (put strike below call strike)."""
    _require_ordered(put_strike, call_strike, "put_strike", "call_strike")
    return [
        Leg("put", put_strike, -1, put_premium, quantity),
        Leg("call", call_strike, -1, call_premium, quantity),
    ]
