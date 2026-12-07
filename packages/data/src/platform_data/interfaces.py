"""Domain interfaces that engines and pages call (spec 05, "Provider interface").

Each is a :class:`typing.Protocol`. Adapter issues supply the implementations.

Every domain method returns ``Result[Sequence[T], ProviderError]`` (D30). A failure is
returned as ``Err(ProviderError)`` and never raised, so callers handle it the same way
they handle :meth:`Provider.fetch`. ``T`` is the typed record of that domain:

- :class:`~platform_data.provider.Observation` for numeric series (Decimal value and
  provenance);
- :class:`~platform_data.records.Headline` for news text;
- :class:`~platform_data.records.FigiMapping` for identifier mappings;
- :class:`~platform_data.records.CotRow` for weekly positioning reports;
- :class:`~platform_data.records.OptionQuote` for option contracts with their quotes.
- :class:`~platform_data.records.Holding13F` for institutional 13F positions.
- :class:`~platform_data.records.DividendRecord` for cash dividend history (#105).

Identifiers are plain ``str`` (ticker, series id, CIK, market id). Dates are ``date``.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Protocol, runtime_checkable

from platform_data.provider import Observation, ProviderError
from platform_data.records import (
    CotRow,
    DividendRecord,
    FigiMapping,
    Headline,
    Holding13F,
    OptionQuote,
)
from platform_data.result import Result


@runtime_checkable
class PriceSource(Protocol):
    def daily(
        self, instrument: str, start: date, end: date
    ) -> Result[Sequence[Observation], ProviderError]: ...

    def quote(
        self, instrument: str
    ) -> Result[Sequence[Observation], ProviderError]: ...


@runtime_checkable
class ChainSource(Protocol):
    def expiries(self, underlying: str) -> Result[Sequence[date], ProviderError]: ...

    def chain(
        self, underlying: str, expiry: date
    ) -> Result[Sequence[OptionQuote], ProviderError]: ...


@runtime_checkable
class DividendSource(Protocol):
    def dividends(
        self, instrument: str, start: date, end: date
    ) -> Result[Sequence[DividendRecord], ProviderError]: ...


@runtime_checkable
class FxRateSource(Protocol):
    def daily(
        self, base: str, quote: str, start: date, end: date
    ) -> Result[Sequence[Observation], ProviderError]: ...


@runtime_checkable
class CurveSource(Protocol):
    def curve(
        self, curve_id: str, as_of: date
    ) -> Result[Sequence[Observation], ProviderError]: ...


@runtime_checkable
class SeriesSource(Protocol):
    """The economics layer (D7a)."""

    def meta(self, series_id: str) -> Result[Sequence[Observation], ProviderError]: ...

    def observations(
        self, series_id: str, start: date, end: date, vintage: date | None = None
    ) -> Result[Sequence[Observation], ProviderError]: ...


@runtime_checkable
class FilingsSource(Protocol):
    def submissions(self, cik: str) -> Result[Sequence[Observation], ProviderError]: ...

    def companyfacts(
        self, cik: str
    ) -> Result[Sequence[Observation], ProviderError]: ...

    def frames(
        self, tag: str, unit: str, period: str
    ) -> Result[Sequence[Observation], ProviderError]: ...


@runtime_checkable
class InsiderTxSource(Protocol):
    """Insider transactions only (SEC Form 4)."""

    def insider_tx(
        self, instrument: str
    ) -> Result[Sequence[Observation], ProviderError]: ...


@runtime_checkable
class OwnershipSource(InsiderTxSource, Protocol):
    def holdings_13f(
        self, instrument: str
    ) -> Result[Sequence[Holding13F], ProviderError]: ...

    def short_interest(
        self, instrument: str
    ) -> Result[Sequence[Observation], ProviderError]: ...


@runtime_checkable
class PredictionSource(Protocol):
    def markets(self, filter: str) -> Result[Sequence[Observation], ProviderError]: ...

    def prices(
        self, market_ids: Sequence[str]
    ) -> Result[Sequence[Observation], ProviderError]: ...


@runtime_checkable
class RateProbSource(Protocol):
    def fomc(self, meeting: str) -> Result[Sequence[Observation], ProviderError]: ...


@runtime_checkable
class VolIndexSource(Protocol):
    def daily(self, index: str) -> Result[Sequence[Observation], ProviderError]: ...


@runtime_checkable
class FactorSource(Protocol):
    def factors(
        self, model: str, freq: str
    ) -> Result[Sequence[Observation], ProviderError]: ...


@runtime_checkable
class PositioningSource(Protocol):
    def cot(self, market: str) -> Result[Sequence[CotRow], ProviderError]: ...


@runtime_checkable
class ReferenceDataSource(Protocol):
    def erp(self) -> Result[Sequence[Observation], ProviderError]: ...

    def industry_betas(self) -> Result[Sequence[Observation], ProviderError]: ...


@runtime_checkable
class IdentifierSource(Protocol):
    def map(
        self, identifiers: Sequence[str]
    ) -> Result[Sequence[FigiMapping], ProviderError]: ...


@runtime_checkable
class NewsSource(Protocol):
    def headlines(
        self, query: str, since: date
    ) -> Result[Sequence[Headline], ProviderError]: ...
