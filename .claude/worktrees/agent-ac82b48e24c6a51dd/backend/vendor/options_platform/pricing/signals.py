"""Model vs market comparison. Positive gap means model above market."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MispricingSignal:
    model_price: float
    market_price: float
    price_gap: float
    price_gap_pct: float | None
    model_vol: float | None
    market_iv: float | None
    iv_gap: float | None


def mispricing(
    model_price: float,
    market_price: float,
    model_vol: float | None = None,
    market_iv: float | None = None,
) -> MispricingSignal:
    gap = model_price - market_price
    pct = gap / market_price if market_price > 0 else None
    iv_gap = None
    if model_vol is not None and market_iv is not None:
        iv_gap = market_iv - model_vol
    return MispricingSignal(
        model_price=model_price,
        market_price=market_price,
        price_gap=gap,
        price_gap_pct=pct,
        model_vol=model_vol,
        market_iv=market_iv,
        iv_gap=iv_gap,
    )