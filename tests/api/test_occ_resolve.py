"""OCC symbol parsing for /api/instruments/resolve (#673). Pure: no database."""

import datetime as dt
from decimal import Decimal

import pytest

from app.api.routers.instruments import parse_occ


def test_parses_nvda_call_with_thousandths_strike():
    root, expiry, right, strike = parse_occ("NVDA270122C00250000")
    assert root == "NVDA"
    assert expiry == dt.date(2027, 1, 22)
    assert right == "C"
    assert strike == Decimal("250")


def test_parses_put_with_fractional_strike():
    root, expiry, right, strike = parse_occ("spy261218p00457500")
    assert (root, right) == ("SPY", "P")
    assert expiry == dt.date(2026, 12, 18)
    assert strike == Decimal("457.5")


@pytest.mark.parametrize(
    "q",
    [
        "AAPL",  # a plain ticker is not an OCC symbol
        "NVDA270122X00250000",  # right must be C or P
        "NVDA271322C00250000",  # month 13 is not a date
        "NVDA270122C00000000",  # zero strike
        "NVDA27122C0025000",  # short field
    ],
)
def test_rejects_non_occ(q):
    assert parse_occ(q) is None
