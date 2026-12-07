# ruff: noqa: E501  (frozen seed rows; long literals are intentional)
"""Seed econ.series with today's FRED list (C14) and BoC V39079 (issue #77, D7a).

The rows are frozen literals copied from ``platform_data.economics.SERIES_SEED``.
A test keeps the two in step. Observations are not seeded here.

Revision ID: 0007
Revises: 0005  (re-parent onto the head after #254 merges)
Create Date: 2026-12-07

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0007"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (id, title, frequency, units, seasonal_adjustment, source)
SEED_ROWS: tuple[tuple[str, str, str, str, str | None, str], ...] = (
    (
        "FRED:FEDFUNDS",
        "Federal Funds Effective Rate",
        "Monthly",
        "Percent",
        "Not seasonally adjusted",
        "fred",
    ),
    (
        "FRED:CPIAUCSL",
        "Consumer Price Index for All Urban Consumers: All Items",
        "Monthly",
        "Index 1982-1984=100",
        "Seasonally adjusted",
        "fred",
    ),
    (
        "FRED:UNRATE",
        "Unemployment Rate",
        "Monthly",
        "Percent",
        "Seasonally adjusted",
        "fred",
    ),
    (
        "FRED:A191RL1Q225SBEA",
        "Real Gross Domestic Product: Percent Change from Preceding Period",
        "Quarterly",
        "Percent Change at Annual Rate",
        "Seasonally adjusted annual rate",
        "fred",
    ),
    (
        "FRED:DGS2",
        "2-Year Treasury Constant Maturity Rate",
        "Daily",
        "Percent",
        "Not seasonally adjusted",
        "fred",
    ),
    (
        "FRED:DGS10",
        "10-Year Treasury Constant Maturity Rate",
        "Daily",
        "Percent",
        "Not seasonally adjusted",
        "fred",
    ),
    (
        "FRED:T10Y2Y",
        "10-Year Minus 2-Year Treasury Constant Maturity Spread",
        "Daily",
        "Percent",
        "Not seasonally adjusted",
        "fred",
    ),
    (
        "FRED:PCEPILFE",
        "Personal Consumption Expenditures Excluding Food and Energy",
        "Monthly",
        "Index 2017=100",
        "Seasonally adjusted",
        "fred",
    ),
    (
        "FRED:T10YIE",
        "10-Year Breakeven Inflation Rate",
        "Daily",
        "Percent",
        "Not seasonally adjusted",
        "fred",
    ),
    (
        "FRED:PAYEMS",
        "All Employees, Total Nonfarm",
        "Monthly",
        "Thousands of Persons",
        "Seasonally adjusted",
        "fred",
    ),
    ("FRED:ICSA", "Initial Claims", "Weekly", "Number", "Seasonally adjusted", "fred"),
    (
        "FRED:INDPRO",
        "Industrial Production: Total Index",
        "Monthly",
        "Index 2017=100",
        "Seasonally adjusted",
        "fred",
    ),
    (
        "FRED:UMCSENT",
        "University of Michigan: Consumer Sentiment",
        "Monthly",
        "Index 1966:Q1=100",
        "Not seasonally adjusted",
        "fred",
    ),
    (
        "FRED:VIXCLS",
        "CBOE Volatility Index: VIX",
        "Daily",
        "Index",
        "Not seasonally adjusted",
        "fred",
    ),
    (
        "FRED:BAMLH0A0HYM2",
        "ICE BofA US High Yield Index Option-Adjusted Spread",
        "Daily",
        "Percent",
        "Not seasonally adjusted",
        "fred",
    ),
    (
        "FRED:DTWEXBGS",
        "Nominal Broad U.S. Dollar Index",
        "Daily",
        "Index Jan 2006=100",
        "Not seasonally adjusted",
        "fred",
    ),
    (
        "FRED:DCOILWTICO",
        "Crude Oil Prices: West Texas Intermediate (WTI)",
        "Daily",
        "Dollars per Barrel",
        "Not seasonally adjusted",
        "fred",
    ),
    (
        "FRED:M2SL",
        "M2",
        "Monthly",
        "Billions of Dollars",
        "Seasonally adjusted",
        "fred",
    ),
    (
        "FRED:RSXFS",
        "Advance Retail Sales: Retail Trade",
        "Monthly",
        "Millions of Dollars",
        "Seasonally adjusted",
        "fred",
    ),
    (
        "BOC:V39079",
        "Target for the Overnight Rate (Bank of Canada policy rate)",
        "Daily",
        "Percent",
        None,
        "boc_valet",
    ),
)

_NOTES = "seed metadata recorded from the FRED series page; re-check units before use"


def upgrade() -> None:
    for sid, title, freq, units, sa, source in SEED_ROWS:
        op.execute(
            "INSERT INTO econ.series (id, title, frequency, units, seasonal_adjustment, notes, source) VALUES ("
            + ", ".join(_sql(v) for v in (sid, title, freq, units, sa, _NOTES, source))
            + ")"
        )


def downgrade() -> None:
    ids = ", ".join(_sql(row[0]) for row in SEED_ROWS)
    op.execute(f"DELETE FROM econ.series WHERE id IN ({ids})")


def _sql(value: str | None) -> str:
    if value is None:
        return "NULL"
    return "'" + value.replace("'", "''") + "'"
