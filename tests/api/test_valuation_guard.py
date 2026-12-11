"""A negative fair value is unavailable, not a number."""

from decimal import Decimal

import pytest

from app.api.valuation.assumptions import Unavailable
from app.api.valuation.service import require_usable_fair_value


def test_zero_and_positive_values_pass():
    require_usable_fair_value(Decimal("0"))
    require_usable_fair_value(Decimal("152.61"))


def test_negative_value_is_unavailable_with_a_reason():
    with pytest.raises(Unavailable, match="negative fair value per share"):
        require_usable_fair_value(Decimal("-2.54"))
