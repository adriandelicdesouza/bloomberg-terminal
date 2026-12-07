"""Cross-package check (#103): a Treasury priced off its own par curve is at par.

The par yield curve is defined so that a bond whose coupon equals the par yield prices
at 100. Bootstrapping the Treasury par curve (platform_data, #78) and pricing such a
note with portfolio.bonds must give 100 within a small tolerance (the gap comes from
ACT/365 discounting times versus the half-year grid of the bootstrap).
"""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

pytest.importorskip("platform_data")
from platform_data.adapters.treasury import TENORS, parse_feed  # noqa: E402
from platform_data.zero_curve import bootstrap, zero_rate  # noqa: E402
from portfolio.bonds import BondPricer, BondTerms  # noqa: E402

FIXTURE = (
    Path(__file__).resolve().parents[1]
    / "packages/data/tests/adapters/fixtures/treasury/par_202611.xml"
)


@pytest.mark.parametrize(
    "tenor,years", [("2Y", 2), ("5Y", 5), ("10Y", 10), ("30Y", 30)]
)
def test_par_bond_prices_at_100(tenor, years):
    d, par = parse_feed(FIXTURE.read_bytes())[0]
    curve = bootstrap({TENORS[t][1]: v for t, v in par.items()}, d, "treasury")
    coupon = par[tenor] / 100
    bond = BondTerms(coupon, 2, "ACT/ACT", d, date(d.year + years, d.month, d.day))
    price = BondPricer(curve, zero_rate, env={}).price(bond, d)
    assert abs(price.clean - Decimal(100)) < Decimal("0.15"), price.clean
    assert abs(price.ytm - coupon) < Decimal("0.0003")
