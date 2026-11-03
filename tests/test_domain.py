from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from options_platform.domain import (
    EquityQuote,
    OptionContract,
    OptionQuote,
    OptionType,
    Security,
)


@pytest.fixture
def contract():
    return OptionContract(
        underlying="AAPL",
        expiration=date(2027, 1, 15),
        strike=Decimal("250"),
        option_type=OptionType.CALL,
    )


def test_valid_option_contract(contract):
    assert contract.underlying == "AAPL"
    assert contract.strike == Decimal("250")


def test_negative_strike_rejected():
    with pytest.raises(ValidationError):
        OptionContract(
            underlying="AAPL",
            expiration=date(2027, 1, 15),
            strike=Decimal("-10"),
            option_type=OptionType.CALL,
        )


def test_bid_above_ask_rejected(contract):
    with pytest.raises(ValidationError):
        OptionQuote(
            contract=contract,
            timestamp=datetime.now(UTC),
            bid=Decimal("5"),
            ask=Decimal("4"),
        )


def test_missing_open_interest_remains_missing(contract):
    quote = OptionQuote(
        contract=contract,
        timestamp=datetime.now(UTC),
        bid=Decimal("4"),
        ask=Decimal("5"),
    )
    assert quote.open_interest is None


def test_valid_equity_quote():
    quote = EquityQuote(
        security=Security(symbol="AAPL"),
        timestamp=datetime.now(UTC),
        price=Decimal("250"),
        volume=1000,
    )
    assert quote.price == Decimal("250")
