"""De-Americanise one quote: American IV by CRR with discrete dividends, then European-equivalent
IV and the early-exercise premium (#107, D19a.4).

Method (escrowed dividend model):
1. Subtract the PV of every dividend with an ex-date before expiry from spot. The result is the
   escrowed spot used in the tree and in BSM. The tree then runs with no continuous yield.
2. Solve for the vol at which the CRR American price matches the market mid. This is the
   American IV.
3. Early-exercise premium (EEP) = CRR American price minus CRR European price at that vol, on the
   same tree. Tree error largely cancels in the difference.
4. European-equivalent IV: the vol at which BSM on the escrowed spot gives mid - EEP.

Outputs are floats (analytics output, labelled as such). The tree's vol floor applies (see
``pricing.binomial``).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from options_platform.domain import ExerciseStyle, OptionType
from options_platform.pricing.binomial import DEFAULT_TREE_STEPS, crr_price
from options_platform.pricing.bsm import bsm_price
from options_platform.pricing.implied_vol import solve_implied_vol

METHOD = "crr_escrowed_dividends"


@dataclass(frozen=True)
class DeAmericanised:
    american_iv: float
    european_iv: float
    early_exercise_premium: float  # price units, CRR American minus CRR European at american_iv
    dividends_used: int  # dividends with ex-date before expiry
    escrowed_spot: float
    steps: int
    method: str = METHOD


def escrowed_spot(
    spot: float, rate: float, expiry_years: float, dividends: Sequence[tuple[float, float]]
) -> tuple[float, int]:
    """(spot less PV of dividends before expiry, count used).

    Dividends are (years to ex, amount).
    """
    pv = 0.0
    used = 0
    for years_to_ex, amount in dividends:
        if amount < 0 or years_to_ex < 0:
            raise ValueError("dividend years and amounts must be non-negative")
        if 0.0 < years_to_ex < expiry_years:
            pv += amount * math.exp(-rate * years_to_ex)
            used += 1
    adjusted = spot - pv
    if adjusted <= 0:
        raise ValueError("escrowed spot is not positive")
    return adjusted, used


def deamericanise(
    market_mid: float,
    spot: float,
    strike: float,
    expiry_years: float,
    rate: float,
    option_type: OptionType,
    dividends: Sequence[tuple[float, float]] = (),
    *,
    steps: int = DEFAULT_TREE_STEPS,
) -> DeAmericanised:
    """Decompose one American quote. Raises ``ValueError`` when no vol reproduces the mid."""
    if market_mid <= 0 or spot <= 0 or strike <= 0 or expiry_years <= 0:
        raise ValueError("mid, spot, strike and expiry must be positive")
    s_adj, used = escrowed_spot(spot, rate, expiry_years, dividends)

    def american(vol: float) -> float:
        return crr_price(
            s_adj, strike, expiry_years, rate, vol, option_type, ExerciseStyle.AMERICAN, 0.0, steps
        )

    american_iv = solve_implied_vol(market_mid, american)
    european_tree = crr_price(
        s_adj,
        strike,
        expiry_years,
        rate,
        american_iv,
        option_type,
        ExerciseStyle.EUROPEAN,
        0.0,
        steps,
    )
    eep = american(american_iv) - european_tree
    euro_target = market_mid - eep
    if euro_target <= 0:
        raise ValueError("European-equivalent price is not positive")
    european_iv = solve_implied_vol(
        euro_target,
        lambda v: bsm_price(s_adj, strike, expiry_years, rate, v, option_type),
    )
    return DeAmericanised(
        american_iv=american_iv,
        european_iv=european_iv,
        early_exercise_premium=eep,
        dividends_used=used,
        escrowed_spot=s_adj,
        steps=steps,
    )
