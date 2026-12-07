"""Option marks (D10): accepted quote, else CRR/BSM model, else manual.

Order of precedence for one contract on one date:

1. ``quote``: the accepted two-sided mid from the chain, if it passes ``checked_mid`` (D34 spread
   limit, American exercise by default, so the mid is not below intrinsic value).
2. ``model_crr`` (American contracts) or ``model_bsm`` (European), when the quote is rejected and
   a vol is available. The vol is the last accepted IV, which is always flagged stale with its
   age until the vol surface lands.
3. ``manual``: a value supplied by the owner. Without one the mark has no value and must not be
   stored.

Every mark records its method, its source, the quote-rejection reason (if any) and, for model
marks, the inputs and a hash of them. Values are Decimal at this boundary; the model prices are
floats from the pricers and are converted once here.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum

from options_platform.data.quotes import checked_mid
from options_platform.domain import ExerciseStyle, OptionQuote
from options_platform.pricing.binomial import crr_price_detail
from options_platform.pricing.bsm import bsm_price

# Decimal places for model prices stored as Decimal (per share, currency units).
MODEL_PRICE_DP = 6


class MarkMethod(StrEnum):
    QUOTE = "quote"
    MODEL_CRR = "model_crr"
    MODEL_BSM = "model_bsm"
    MANUAL = "manual"


@dataclass(frozen=True)
class Mark:
    """One option mark. ``value`` is per share; None means no value could be produced."""

    value: Decimal | None
    method: MarkMethod
    source: str
    as_of: dt.date
    is_model: bool
    # Why the quote was not used, or None when the quote was accepted.
    quote_rejection: str | None = None
    # Model marks only.
    vol: float | None = None
    vol_source: str | None = None
    vol_as_of: dt.date | None = None
    vol_stale: bool = False
    vol_age_days: int | None = None
    vol_floored: bool = False
    inputs: dict = field(default_factory=dict)
    inputs_hash: str | None = None


def _inputs_hash(inputs: dict) -> str:
    canonical = json.dumps(inputs, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


class OptionMarker:
    """Marks one option quote. Stateless; the caller supplies spot, rate, yield and vol inputs."""

    def __init__(self, *, crr_steps: int | None = None):
        # None uses the pricer default (DEFAULT_TREE_STEPS).
        self._crr_steps = crr_steps

    def mark(
        self,
        quote: OptionQuote,
        *,
        spot: float,
        as_of: dt.date,
        rate: float = 0.0,
        dividend_yield: float = 0.0,
        last_accepted_iv: float | None = None,
        last_accepted_iv_date: dt.date | None = None,
        manual_value: Decimal | None = None,
        manual_source: str = "owner override",
    ) -> Mark:
        contract = quote.contract
        exercise = contract.exercise_style
        exercise_arg = "american" if exercise is ExerciseStyle.AMERICAN else "european"
        strike = float(contract.strike)
        t_years = (contract.expiration - as_of).days / 365.0

        # 1. Accepted quote. Bid or ask None fails inside checked_mid as "missing bid or ask".
        bid = None if quote.bid is None else float(quote.bid)
        ask = None if quote.ask is None else float(quote.ask)
        mid_float, rejection = checked_mid(
            bid,
            ask,
            spot,
            strike,
            contract.option_type,
            exercise=exercise_arg,
            rate=rate,
            div_yield=dividend_yield,
            t_years=t_years if exercise_arg == "european" else None,
        )
        if rejection is None and mid_float is not None:
            # Exact Decimal mid from the quoted prices, not the float used for the check.
            mid = (quote.bid + quote.ask) / Decimal(2)
            return Mark(
                value=mid,
                method=MarkMethod.QUOTE,
                source=f"{quote.timestamp_provenance.value} chain quote",
                as_of=as_of,
                is_model=False,
            )

        # 2. Model, when the quote is rejected and a vol and time are available.
        model_mark = self._model_mark(
            contract,
            spot=spot,
            as_of=as_of,
            t_years=t_years,
            rate=rate,
            dividend_yield=dividend_yield,
            strike=strike,
            last_accepted_iv=last_accepted_iv,
            last_accepted_iv_date=last_accepted_iv_date,
            rejection=rejection,
        )
        if model_mark is not None:
            return model_mark

        # 3. Manual override, always labelled.
        return Mark(
            value=manual_value,
            method=MarkMethod.MANUAL,
            source=manual_source if manual_value is not None else "none: no usable quote or model",
            as_of=as_of,
            is_model=False,
            quote_rejection=rejection,
        )

    def _model_mark(
        self,
        contract,
        *,
        spot: float,
        as_of: dt.date,
        t_years: float,
        rate: float,
        dividend_yield: float,
        strike: float,
        last_accepted_iv: float | None,
        last_accepted_iv_date: dt.date | None,
        rejection: str | None,
    ) -> Mark | None:
        if last_accepted_iv is None or last_accepted_iv_date is None:
            return None
        if not (last_accepted_iv > 0) or t_years <= 0 or spot <= 0 or strike <= 0:
            return None

        vol = float(last_accepted_iv)
        age_days = (as_of - last_accepted_iv_date).days
        american = contract.exercise_style is ExerciseStyle.AMERICAN
        inputs = {
            "model": "crr" if american else "bsm",
            "option_type": str(contract.option_type.value),
            "exercise": contract.exercise_style.value,
            "spot": spot,
            "strike": strike,
            "t_years": t_years,
            "rate": rate,
            "dividend_yield": dividend_yield,
            "vol": vol,
            "vol_source": "last_accepted_iv",
            "vol_as_of": last_accepted_iv_date.isoformat(),
        }

        if american:
            if self._crr_steps is None:
                result = crr_price_detail(
                    spot,
                    strike,
                    t_years,
                    rate,
                    vol,
                    contract.option_type,
                    ExerciseStyle.AMERICAN,
                    dividend_yield,
                )
            else:
                result = crr_price_detail(
                    spot,
                    strike,
                    t_years,
                    rate,
                    vol,
                    contract.option_type,
                    ExerciseStyle.AMERICAN,
                    dividend_yield,
                    self._crr_steps,
                )
            price, floored = result.price, result.floored
            inputs["steps"] = self._crr_steps
            inputs["vol_used"] = result.vol_used
            method = MarkMethod.MODEL_CRR
        else:
            price = bsm_price(
                spot, strike, t_years, rate, vol, contract.option_type, dividend_yield
            )
            floored = False
            method = MarkMethod.MODEL_BSM

        inputs["vol_floored"] = floored
        value = Decimal(f"{max(price, 0.0):.{MODEL_PRICE_DP}f}")
        return Mark(
            value=value,
            method=method,
            source=f"{method.value} (vol: last accepted IV, stale)",
            as_of=as_of,
            is_model=True,
            quote_rejection=rejection,
            vol=vol,
            vol_source="last_accepted_iv",
            vol_as_of=last_accepted_iv_date,
            vol_stale=True,
            vol_age_days=age_days,
            vol_floored=floored,
            inputs=inputs,
            inputs_hash=_inputs_hash(inputs),
        )
