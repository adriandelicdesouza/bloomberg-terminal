"""Model Greeks, net Greek rollup and expiry pin-risk warnings for PORT (#745)."""

from decimal import Decimal

import pytest

from app.api.option_greeks import model_greeks, pin_warning, rollup


def test_european_uses_bsm_and_labels_it():
    label, g = model_greeks(100, 100, 0.25, 0.04, 0.2, "C", "European")
    assert label == "model_bsm"
    assert 0.5 < g["delta"] < 0.65
    assert g["gamma"] > 0
    assert g["theta"] < 0  # long option decays, per day
    assert g["vega"] > 0  # per 1 vol point


def test_american_uses_crr_and_put_delta_is_negative():
    label, g = model_greeks(100, 100, 0.25, 0.04, 0.2, "P", "American")
    assert label == "model_crr"
    assert -1 < g["delta"] < 0


def test_invalid_inputs_return_none_not_zero():
    assert model_greeks(100, 100, 0.0, 0.04, 0.2, "C", "European") is None
    assert model_greeks(100, 100, 0.25, 0.04, 0.0, "C", "European") is None


def test_rollup_nets_long_equity_against_short_call_in_decimal():
    lines = [
        {
            "kind": "equity",
            "underlying": "ABC",
            "spot": Decimal("50"),
            "qty": Decimal(200),
        },
        {
            "kind": "option",
            "underlying": "ABC",
            "spot": Decimal("50"),
            "qty": Decimal(-1),
            "mult": Decimal(100),
            "delta": Decimal("0.5"),
            "theta": Decimal("-0.02"),
            "vega": Decimal("0.08"),
        },
    ]
    (row,) = rollup(lines)
    assert row["delta_shares"] == "150.00"
    assert row["delta_usd"] == "7500.00"
    assert row["theta_usd_day"] == "2.00"  # short option earns decay
    assert row["vega_usd_per_vol_pt"] == "-8.00"


@pytest.mark.parametrize(
    ("spot", "right", "dte", "code"),
    [
        ("100.5", "C", 5, "pin"),  # within 2% of strike
        ("110", "C", 5, "itm"),  # ITM call
        ("90", "P", 14, "itm"),  # ITM put on the 14-day edge
        ("90", "C", 5, None),  # OTM, far from strike
        ("100", "C", 15, None),  # beyond 14 DTE
        ("100", "C", -1, None),  # expired
    ],
)
def test_pin_warning(spot, right, dte, code):
    hit = pin_warning(Decimal(spot), Decimal(100), right, dte)
    assert (hit[0] if hit else None) == code
