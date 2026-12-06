"""Single-expiry volatility smile: implied vol per strike."""

from __future__ import annotations

from dataclasses import dataclass

from options_platform.domain import OptionType
from options_platform.pricing.implied_vol import bsm_implied_vol


@dataclass(frozen=True)
class SmilePoint:
    strike: float
    option_type: OptionType
    mid_price: float
    implied_vol: float | None


def smile(
    quotes: list[tuple[float, OptionType, float]],
    spot: float,
    t: float,
    rate: float,
    q: float = 0.0,
) -> list[SmilePoint]:
    """quotes: (strike, option_type, mid_price). Points that fail to solve get implied_vol=None."""
    points: list[SmilePoint] = []
    for strike, option_type, mid in quotes:
        try:
            iv = bsm_implied_vol(mid, spot, strike, t, rate, option_type, q)
        except ValueError:
            iv = None
        points.append(
            SmilePoint(strike=strike, option_type=option_type, mid_price=mid, implied_vol=iv)
        )
    return sorted(points, key=lambda p: p.strike)
