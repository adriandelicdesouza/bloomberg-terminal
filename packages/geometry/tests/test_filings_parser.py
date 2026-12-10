"""Filings parser on a small committed XBRL fixture (issue #7).

tests/fixtures/facts_small.json has seven fiscal years (2018 to 2024), revenue growing exactly 10% a
year from $1bn, EBIT margin 20%, tax 25% of pretax, D&A 5%, capex 6% and 100m diluted shares. Every
driver the parser reads
from filings should therefore come back at a known value.
"""

import json
from datetime import date
from pathlib import Path

import pytest

from nd_geometry.filings import company_from_facts

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "facts_small.json"


@pytest.fixture(scope="module")
def raw():
    return json.loads(FIXTURE.read_text())


def test_fiscal_year_and_base_revenue_in_millions(raw):
    c = company_from_facts(raw, ticker="FIX")
    assert c.fiscal_year_end == date(2024, 12, 31)
    assert c.base_revenue == pytest.approx(
        1000 * 1.1**6, rel=1e-6
    )  # $1bn grown 10% for six years, in $m
    assert c.shares == pytest.approx(100.0)


@pytest.mark.parametrize(
    "driver, expected",
    [
        ("revenue_growth", 0.10),
        ("ebit_margin", 0.20),
        ("tax_rate", 0.25),
        ("capex_pct", 0.06),
        ("da_pct", 0.05),
    ],
)
def test_filed_drivers_match_the_fixture(raw, driver, expected):
    # The adopted revenue centre shift (issue #360) moves revenue_growth; check the filed value.
    c = company_from_facts(raw, ticker="FIX", revenue_shift=0.0)
    spec = c.drivers[driver]
    assert spec.source == "filings"
    assert spec.base == pytest.approx(expected, abs=1e-4)
    assert spec.low <= spec.base <= spec.high


def test_drivers_without_filings_fall_back_to_labelled_defaults(raw):
    c = company_from_facts(raw, ticker="FIX")
    assert c.drivers["wacc"].source == "default"
    assert c.drivers["terminal_growth"].source == "default"


def test_as_of_hides_filings_made_after_that_date(raw):
    # The FY2024 10-K is filed on 2025-03-01 in the fixture, so an earlier as_of must not see it.
    c = company_from_facts(raw, ticker="FIX", as_of=date(2025, 1, 15))
    assert c.fiscal_year_end == date(2023, 12, 31)


def test_adopted_revenue_band_is_the_default(raw):
    from nd_geometry.filings import (
        ADOPTED_REVENUE_SHIFT,
        ADOPTED_REVENUE_WIDTH,
    )

    default = company_from_facts(raw, ticker="FIX").drivers["revenue_growth"]
    narrow = company_from_facts(raw, ticker="FIX", revenue_width=1.0, revenue_shift=0.0).drivers[
        "revenue_growth"
    ]
    assert default.base == pytest.approx(narrow.base + ADOPTED_REVENUE_SHIFT, abs=1e-9)
    assert default.high - default.low > narrow.high - narrow.low
    assert ADOPTED_REVENUE_WIDTH == 6.0
