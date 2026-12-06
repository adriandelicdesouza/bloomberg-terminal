"""Domain interfaces that engines and pages call (spec 05, "Provider interface").

Each is a :class:`typing.Protocol`. Adapter issues supply the implementations. Methods
return :class:`~platform_data.provider.Observation` rows, so provenance travels with
every value. Methods whose result shape is defined by a later adapter issue are listed
here with ``Sequence[Observation]`` and will be narrowed when that issue lands.

Identifiers are plain ``str`` (ticker, series id, CIK, market id). Dates are ``date``.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Protocol

from platform_data.provider import Observation


class PriceSource(Protocol):
    def daily(
        self, instrument: str, start: date, end: date
    ) -> Sequence[Observation]: ...

    def quote(self, instrument: str) -> Observation: ...


class ChainSource(Protocol):
    def expiries(self, underlying: str) -> Sequence[date]: ...

    def chain(self, underlying: str, expiry: date) -> Sequence[Observation]: ...


class FxRateSource(Protocol):
    def daily(
        self, base: str, quote: str, start: date, end: date
    ) -> Sequence[Observation]: ...


class CurveSource(Protocol):
    def curve(self, curve_id: str, as_of: date) -> Sequence[Observation]: ...


class SeriesSource(Protocol):
    """The economics layer (D7a)."""

    def meta(self, series_id: str) -> Observation: ...

    def observations(
        self, series_id: str, start: date, end: date, vintage: date | None = None
    ) -> Sequence[Observation]: ...


class FilingsSource(Protocol):
    def submissions(self, cik: str) -> Sequence[Observation]: ...

    def companyfacts(self, cik: str) -> Sequence[Observation]: ...

    def frames(self, tag: str, unit: str, period: str) -> Sequence[Observation]: ...


class OwnershipSource(Protocol):
    def holdings_13f(self, instrument: str) -> Sequence[Observation]: ...

    def insider_tx(self, instrument: str) -> Sequence[Observation]: ...

    def short_interest(self, instrument: str) -> Sequence[Observation]: ...


class PredictionSource(Protocol):
    def markets(self, filter: str) -> Sequence[Observation]: ...

    def prices(self, market_ids: Sequence[str]) -> Sequence[Observation]: ...


class RateProbSource(Protocol):
    def fomc(self, meeting: str) -> Sequence[Observation]: ...


class VolIndexSource(Protocol):
    def daily(self, index: str) -> Sequence[Observation]: ...


class FactorSource(Protocol):
    def factors(self, model: str, freq: str) -> Sequence[Observation]: ...


class PositioningSource(Protocol):
    def cot(self, market: str) -> Sequence[Observation]: ...


class ReferenceDataSource(Protocol):
    def erp(self) -> Sequence[Observation]: ...

    def industry_betas(self) -> Sequence[Observation]: ...


class IdentifierSource(Protocol):
    def map(self, identifiers: Sequence[str]) -> Sequence[Observation]: ...


class NewsSource(Protocol):
    def headlines(self, query: str, since: date) -> Sequence[Observation]: ...
