from datetime import UTC, date, datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class OptionType(StrEnum):
    CALL = "call"
    PUT = "put"


class ExerciseStyle(StrEnum):
    AMERICAN = "american"
    EUROPEAN = "european"


class Provenance(StrEnum):
    """Where a market-data field came from. UNKNOWN means the source did not supply it."""

    YFINANCE = "yfinance"
    # A documented convention, not read from a source (for example the 100-share US equity option
    # multiplier). It has a value, and the value is labelled as assumed (#43).
    CONVENTION = "convention"
    UNKNOWN = "unknown"


def check_provenance(name: str, value, provenance: Provenance) -> None:
    """A field has a value if and only if its provenance says a source supplied it."""
    if value is None and provenance is not Provenance.UNKNOWN:
        raise ValueError(f"{name} is missing but its provenance is {provenance.value}")
    if value is not None and provenance is Provenance.UNKNOWN:
        raise ValueError(f"{name} has a value but its provenance is unknown")


class Security(BaseModel):
    model_config = ConfigDict(frozen=True)

    symbol: str = Field(min_length=1)
    exchange: str | None = None
    currency: str = "USD"


class OptionContract(BaseModel):
    model_config = ConfigDict(frozen=True)

    underlying: str = Field(min_length=1)
    expiration: date
    strike: Decimal = Field(gt=0)
    option_type: OptionType
    exercise_style: ExerciseStyle = ExerciseStyle.AMERICAN
    # Default is the US listed equity option convention (100 shares), labelled as a convention
    # rather than a value read from a source (#43).
    contract_multiplier: int = Field(default=100, gt=0)
    contract_multiplier_provenance: Provenance = Provenance.CONVENTION

    @model_validator(mode="after")
    def validate_expiration(self):
        if self.expiration < date.today():
            raise ValueError("Option expiration cannot be in the past")
        return self

    @model_validator(mode="after")
    def validate_multiplier_provenance(self):
        check_provenance(
            "contract_multiplier", self.contract_multiplier, self.contract_multiplier_provenance
        )
        return self


class OptionQuote(BaseModel):
    model_config = ConfigDict(frozen=True)

    contract: OptionContract
    # Required. timestamp_provenance records where the time came from; UNKNOWN if not stated.
    timestamp: datetime
    timestamp_provenance: Provenance = Provenance.UNKNOWN
    bid: Decimal | None = Field(default=None, ge=0)
    ask: Decimal | None = Field(default=None, ge=0)
    last: Decimal | None = Field(default=None, ge=0)
    volume: int | None = Field(default=None, ge=0)
    volume_provenance: Provenance = Provenance.UNKNOWN
    open_interest: int | None = Field(default=None, ge=0)
    open_interest_provenance: Provenance = Provenance.UNKNOWN
    implied_volatility: float | None = Field(default=None, gt=0)
    contract_multiplier: int | None = Field(default=None, gt=0)
    contract_multiplier_provenance: Provenance = Provenance.UNKNOWN

    @model_validator(mode="after")
    def validate_market(self):
        if self.bid is not None and self.ask is not None:
            if self.bid > self.ask:
                raise ValueError("Bid cannot exceed ask")
        return self

    @model_validator(mode="after")
    def validate_provenance(self):
        check_provenance("volume", self.volume, self.volume_provenance)
        check_provenance("open_interest", self.open_interest, self.open_interest_provenance)
        check_provenance(
            "contract_multiplier", self.contract_multiplier, self.contract_multiplier_provenance
        )
        return self


class EquityQuote(BaseModel):
    model_config = ConfigDict(frozen=True)

    security: Security
    timestamp: datetime
    price: Decimal = Field(gt=0)
    volume: int | None = Field(default=None, ge=0)


class MarketSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)

    timestamp: datetime
    equity: EquityQuote
    options: tuple[OptionQuote, ...] = ()


def utc_now() -> datetime:
    return datetime.now(UTC)
