from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from options_platform.domain import (
    EquityQuote,
    OptionContract,
    OptionQuote,
    OptionType,
    Provenance,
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


def test_optional_provenance_fields_default_to_unknown(contract):
    quote = OptionQuote(contract=contract, timestamp=datetime.now(UTC))
    assert quote.volume is None and quote.volume_provenance is Provenance.UNKNOWN
    assert quote.open_interest is None and quote.open_interest_provenance is Provenance.UNKNOWN
    assert quote.contract_multiplier is None
    assert quote.contract_multiplier_provenance is Provenance.UNKNOWN
    assert quote.timestamp_provenance is Provenance.UNKNOWN


def test_source_supplied_values_carry_their_provenance(contract):
    quote = OptionQuote(
        contract=contract,
        timestamp=datetime.now(UTC),
        volume=10,
        volume_provenance=Provenance.YFINANCE,
        open_interest=0,
        open_interest_provenance=Provenance.YFINANCE,
        contract_multiplier=100,
        contract_multiplier_provenance=Provenance.YFINANCE,
        timestamp_provenance=Provenance.YFINANCE,
    )
    assert quote.volume == 10 and quote.open_interest == 0
    assert quote.contract_multiplier == 100


def test_value_without_provenance_is_rejected(contract):
    with pytest.raises(ValidationError):
        OptionQuote(contract=contract, timestamp=datetime.now(UTC), volume=10)


def test_provenance_without_value_is_rejected(contract):
    with pytest.raises(ValidationError):
        OptionQuote(
            contract=contract,
            timestamp=datetime.now(UTC),
            contract_multiplier_provenance=Provenance.YFINANCE,
        )


def test_contract_multiplier_must_be_positive_when_given(contract):
    with pytest.raises(ValidationError):
        OptionQuote(
            contract=contract,
            timestamp=datetime.now(UTC),
            contract_multiplier=0,
            contract_multiplier_provenance=Provenance.YFINANCE,
        )


def test_valid_equity_quote():
    quote = EquityQuote(
        security=Security(symbol="AAPL"),
        timestamp=datetime.now(UTC),
        price=Decimal("250"),
        volume=1000,
    )
    assert quote.price == Decimal("250")
