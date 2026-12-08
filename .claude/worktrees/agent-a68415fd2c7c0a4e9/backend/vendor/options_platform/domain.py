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
    contract_multiplier: int = Field(default=100, gt=0)

    @model_validator(mode="after")
    def validate_expiration(self):
        if self.expiration < date.today():
            raise ValueError("Option expiration cannot be in the past")
        return self


class OptionQuote(BaseModel):
    model_config = ConfigDict(frozen=True)

    contract: OptionContract
    timestamp: datetime
    bid: Decimal | None = Field(default=None, ge=0)
    ask: Decimal | None = Field(default=None, ge=0)
    last: Decimal | None = Field(default=None, ge=0)
    volume: int | None = Field(default=None, ge=0)
    open_interest: int | None = Field(default=None, ge=0)
    implied_volatility: float | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def validate_market(self):
        if self.bid is not None and self.ask is not None:
            if self.bid > self.ask:
                raise ValueError("Bid cannot exceed ask")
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
