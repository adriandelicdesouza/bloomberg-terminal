"""Option marks (#104, D10): quote, then CRR/BSM model, then manual. Each path is tested."""

import datetime as dt
from decimal import Decimal

import pytest

from options_platform.domain import (
    ExerciseStyle,
    OptionContract,
    OptionQuote,
    OptionType,
    Provenance,
)
from options_platform.marks import MarkMethod, OptionMarker
from options_platform.pricing.binomial import crr_price
from options_platform.pricing.bsm import bsm_price

AS_OF = dt.date.today()
EXPIRY = AS_OF + dt.timedelta(days=180)
T = (EXPIRY - AS_OF).days / 365.0
SPOT = 100.0
STRIKE = Decimal("100")
RATE = 0.04
Q = 0.01
IV = 0.25
IV_DATE = AS_OF - dt.timedelta(days=3)
TS = dt.datetime(2026, 12, 7, 15, 0, tzinfo=dt.UTC)


def _quote(bid, ask, *, style=ExerciseStyle.AMERICAN, option_type=OptionType.PUT, strike=STRIKE):
    contract = OptionContract(
        underlying="XYZ",
        expiration=EXPIRY,
        strike=strike,
        option_type=option_type,
        exercise_style=style,
    )
    return OptionQuote(
        contract=contract,
        timestamp=TS,
        timestamp_provenance=Provenance.YFINANCE,
        bid=None if bid is None else Decimal(str(bid)),
        ask=None if ask is None else Decimal(str(ask)),
    )


def _mark(quote, **kw):
    args = dict(spot=SPOT, as_of=AS_OF, rate=RATE, dividend_yield=Q)
    args.update(kw)
    return OptionMarker().mark(quote, **args)


# Quote path -----------------------------------------------------------------------------------


def test_accepted_quote_gives_decimal_mid_and_quote_method():
    m = _mark(_quote(5.00, 5.20), last_accepted_iv=IV, last_accepted_iv_date=IV_DATE)
    assert m.method is MarkMethod.QUOTE
    assert m.value == Decimal("5.10")
    assert isinstance(m.value, Decimal)
    assert m.is_model is False
    assert m.quote_rejection is None
    assert m.source == "yfinance chain quote"
    assert m.inputs_hash is None


def test_quote_at_spread_limit_is_accepted():
    # bid 7, ask 9: relative spread exactly 0.25 (D34 limit is inclusive).
    m = _mark(_quote(7.0, 9.0))
    assert m.method is MarkMethod.QUOTE
    assert m.value == Decimal("8.0")


# Missing and zero sides -----------------------------------------------------------------------


@pytest.mark.parametrize("bid,ask", [(None, 5.2), (5.0, None), (None, None)])
def test_none_bid_or_ask_rejects_quote_and_no_model_or_manual_gives_none(bid, ask):
    m = _mark(_quote(bid, ask))
    assert m.method is MarkMethod.MANUAL
    assert m.value is None
    assert m.quote_rejection == "missing bid or ask"
    assert "none" in m.source


def test_zero_bid_rejects_quote():
    m = _mark(_quote(0.0, 5.0))
    assert m.quote_rejection == "zero bid or ask"


# Wide and crossed spreads ----------------------------------------------------------------------


def test_wide_spread_rejects_quote_and_uses_model():
    # bid 5, ask 7: mid 6, relative spread 2/6 > 0.25.
    m = _mark(_quote(5.0, 7.0), last_accepted_iv=IV, last_accepted_iv_date=IV_DATE)
    assert m.method is MarkMethod.MODEL_CRR
    assert m.quote_rejection.startswith("spread wider than 25%")


def test_mid_below_intrinsic_rejects_quote():
    # Put strike 100, spot 80: intrinsic 20. Quote mid 10 is below intrinsic.
    m = OptionMarker().mark(
        _quote(9.5, 10.5),
        spot=80.0,
        as_of=AS_OF,
        rate=RATE,
        dividend_yield=Q,
        last_accepted_iv=IV,
        last_accepted_iv_date=IV_DATE,
    )
    assert m.quote_rejection == "mid below intrinsic value"
    assert m.method is MarkMethod.MODEL_CRR


# Model paths ----------------------------------------------------------------------------------


def test_american_model_uses_crr_with_last_accepted_iv_flagged_stale():
    m = _mark(_quote(None, None), last_accepted_iv=IV, last_accepted_iv_date=IV_DATE)
    assert m.method is MarkMethod.MODEL_CRR
    assert m.is_model is True
    assert m.vol == IV
    assert m.vol_source == "last_accepted_iv"
    assert m.vol_stale is True
    assert m.vol_age_days == 3
    assert m.vol_as_of == IV_DATE
    expected = crr_price(SPOT, 100.0, T, RATE, IV, OptionType.PUT, ExerciseStyle.AMERICAN, Q)
    assert m.value == Decimal(f"{expected:.6f}")
    assert m.inputs["model"] == "crr"
    assert m.inputs["dividend_yield"] == Q
    assert m.inputs_hash is not None and len(m.inputs_hash) == 64


def test_european_model_uses_bsm():
    m = _mark(
        _quote(None, None, style=ExerciseStyle.EUROPEAN, option_type=OptionType.CALL),
        last_accepted_iv=IV,
        last_accepted_iv_date=IV_DATE,
    )
    assert m.method is MarkMethod.MODEL_BSM
    assert m.is_model is True
    expected = bsm_price(SPOT, 100.0, T, RATE, IV, OptionType.CALL, Q)
    assert m.value == Decimal(f"{expected:.6f}")
    assert m.inputs["model"] == "bsm"


def test_model_inputs_hash_is_deterministic_and_changes_with_inputs():
    a = _mark(_quote(None, None), last_accepted_iv=IV, last_accepted_iv_date=IV_DATE)
    b = _mark(_quote(None, None), last_accepted_iv=IV, last_accepted_iv_date=IV_DATE)
    c = _mark(_quote(None, None), last_accepted_iv=0.30, last_accepted_iv_date=IV_DATE)
    assert a.inputs_hash == b.inputs_hash
    assert a.inputs_hash != c.inputs_hash


def test_model_mark_carries_quote_rejection_reason():
    m = _mark(_quote(None, 5.0), last_accepted_iv=IV, last_accepted_iv_date=IV_DATE)
    assert m.quote_rejection == "missing bid or ask"
    assert m.method is MarkMethod.MODEL_CRR


def test_no_last_accepted_iv_falls_through_to_manual():
    m = _mark(_quote(None, None))
    assert m.method is MarkMethod.MANUAL
    assert m.value is None
    assert m.is_model is False


def test_non_positive_iv_falls_through_to_manual():
    m = _mark(_quote(None, None), last_accepted_iv=0.0, last_accepted_iv_date=IV_DATE)
    assert m.method is MarkMethod.MANUAL


def test_expired_contract_does_not_model():
    # t <= 0 at as_of: the model is not used.
    m = OptionMarker().mark(
        _quote(None, None),
        spot=SPOT,
        as_of=EXPIRY,
        rate=RATE,
        dividend_yield=Q,
        last_accepted_iv=IV,
        last_accepted_iv_date=IV_DATE,
    )
    assert m.method is MarkMethod.MANUAL


# Manual path ---------------------------------------------------------------------------------


def test_manual_override_is_labelled_and_used_when_no_quote_or_model():
    m = _mark(
        _quote(None, None),
        manual_value=Decimal("4.25"),
        manual_source="owner override 2026-12-07",
    )
    assert m.method is MarkMethod.MANUAL
    assert m.value == Decimal("4.25")
    assert m.source == "owner override 2026-12-07"
    assert m.is_model is False


def test_manual_is_not_used_when_quote_is_accepted():
    m = _mark(_quote(5.0, 5.2), manual_value=Decimal("9"))
    assert m.method is MarkMethod.QUOTE
    assert m.value == Decimal("5.1")
