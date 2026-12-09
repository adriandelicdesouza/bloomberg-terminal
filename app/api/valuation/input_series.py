"""History and CAGR for valuation inputs (spec 12, slice 1). Pure: no database.

Values are Decimal. The browser never computes these; it renders what the API returns.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

WINDOWS = (3, 5, 10)
DEFAULT_WINDOW = 5


def cagr(
    points: list[tuple[dt.date, Decimal | None]], years: int
) -> tuple[Decimal | None, str | None]:
    """Compound growth over ``years`` from the newest point back.

    ``points`` is newest first, one per fiscal year. Returns (rate, base_year), or
    (None, None) when the history is too short, a value is missing, or either end is
    not positive. Nothing is interpolated.
    """
    if len(points) < years + 1:
        return None, None
    end_date, end = points[0]
    base_date, base = points[years]
    if end is None or base is None or end <= 0 or base <= 0:
        return None, None
    rate = (end / base) ** (Decimal(1) / Decimal(years)) - Decimal(1)
    return rate, base_date.isoformat()
