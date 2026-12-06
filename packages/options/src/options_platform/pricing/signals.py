"""Model vs market comparison.

Both gaps use one convention, model minus market: a positive price_gap means the model
prices above the market, and a positive iv_gap means the model vol is above the market IV.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MispricingSignal:
    """Both gaps are model minus market (issue #18):
    price_gap = model_price - market_price (positive: the model prices above the market);
    iv_gap = model_vol - market_iv (positive: the model vol is above the market IV).
    price_gap_pct = price_gap / market_price, or None when the market price is not positive.
    """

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
        iv_gap = model_vol - market_iv
    return MispricingSignal(
        model_price=model_price,
        market_price=market_price,
        price_gap=gap,
        price_gap_pct=pct,
        model_vol=model_vol,
        market_iv=market_iv,
        iv_gap=iv_gap,
    )
