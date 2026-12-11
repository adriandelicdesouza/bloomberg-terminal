"""Marks are converted to the position currency on the same day (BBD.B: CAD listing,
USD trades). fx is USD per unit of each currency."""

import datetime as dt
from decimal import Decimal as D

import pytest
from portfolio.nav import ReconciliationError

from app.worker.revalue import convert_marks

END = dt.date(2026, 12, 9)


def test_cad_mark_becomes_usd_at_the_same_day_rate():
    # 352.10 CAD at 0.7300 USD per CAD = 257.033 USD.
    out = convert_marks(
        {"3": D("352.10")},
        {"3": "CAD"},
        {"3": "USD"},
        {"USD": D(1), "CAD": D("0.7300")},
        END,
    )
    assert out["3"] == D("352.10") * D("0.7300")


def test_same_currency_mark_is_unchanged():
    out = convert_marks(
        {"42": D("349.46")}, {"42": "USD"}, {"42": "USD"}, {"USD": D(1)}, END
    )
    assert out == {"42": D("349.46")}


def test_missing_rate_is_refused_not_left_unconverted():
    with pytest.raises(ReconciliationError):
        convert_marks(
            {"3": D("352.10")}, {"3": "CAD"}, {"3": "USD"}, {"USD": D(1)}, END
        )
