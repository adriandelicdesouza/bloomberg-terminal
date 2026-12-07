# ruff: noqa: E501  (seed metadata and long literals)
"""Economics layer: one ``SeriesSource`` facade over every economic provider (D7a, D30).

Series ids are ``PREFIX:NATIVE``, for example ``FRED:DGS10`` or ``BOC:V39079``. The
prefix names the provider (see :data:`PROVIDER_FOR_PREFIX`) and the native part is
the id the provider understands. Only ids present in a :class:`SeriesRegistry` are
routed, so an unknown id is refused before any HTTP call is made.

The registry rows mirror ``econ.series`` (migration 0006, ORM ``models_econ.Series``).
:data:`SERIES_SEED` is the reference list for that table: today's FRED series from
correction C14 plus Bank of Canada V39079. The migration copies these rows and a test
keeps the two in step.

Every method returns ``Result[Sequence[Observation], ProviderError]`` and never raises
for a provider failure. Vintages are passed through to the adapter unchanged.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from platform_data.interfaces import SeriesSource
from platform_data.provider import ErrorKind, Observation, ProviderError
from platform_data.result import Err, Result

#: Series id prefix -> provider id that the adapter reports in ``Observation.source``.
PROVIDER_FOR_PREFIX: Mapping[str, str] = {"FRED": "fred", "BOC": "boc_valet"}

FACADE_ID = "econ"


@dataclass(frozen=True, slots=True)
class SeriesSpec:
    """One row of ``econ.series``. ``id`` is ``PREFIX:NATIVE``."""

    id: str
    title: str
    frequency: str
    units: str
    seasonal_adjustment: str | None = None
    notes: str | None = None

    @property
    def prefix(self) -> str:
        return split_series_id(self.id)[0]

    @property
    def native_id(self) -> str:
        return split_series_id(self.id)[1]

    @property
    def source(self) -> str:
        return PROVIDER_FOR_PREFIX[self.prefix]


def split_series_id(series_id: str) -> tuple[str, str]:
    """Split ``PREFIX:NATIVE``. Raises ``ValueError`` when the form is wrong."""
    prefix, sep, native = series_id.partition(":")
    if not sep or not prefix or not native:
        raise ValueError(f"series id must be PREFIX:NATIVE, got {series_id!r}")
    return prefix, native


_NOTE_VERIFY = (
    "seed metadata recorded from the FRED series page; re-check units before use"
)

#: Seed rows for ``econ.series``. Correction C14 (FRED list) and BoC V39079.
#: Titles, frequencies and units are descriptive metadata and must be re-checked
#: against each source page; see the notes column.
SERIES_SEED: tuple[SeriesSpec, ...] = (
    SeriesSpec(
        "FRED:FEDFUNDS",
        "Federal Funds Effective Rate",
        "Monthly",
        "Percent",
        "Not seasonally adjusted",
        _NOTE_VERIFY,
    ),
    SeriesSpec(
        "FRED:CPIAUCSL",
        "Consumer Price Index for All Urban Consumers: All Items",
        "Monthly",
        "Index 1982-1984=100",
        "Seasonally adjusted",
        _NOTE_VERIFY,
    ),
    SeriesSpec(
        "FRED:UNRATE",
        "Unemployment Rate",
        "Monthly",
        "Percent",
        "Seasonally adjusted",
        _NOTE_VERIFY,
    ),
    SeriesSpec(
        "FRED:A191RL1Q225SBEA",
        "Real Gross Domestic Product: Percent Change from Preceding Period",
        "Quarterly",
        "Percent Change at Annual Rate",
        "Seasonally adjusted annual rate",
        _NOTE_VERIFY,
    ),
    SeriesSpec(
        "FRED:DGS2",
        "2-Year Treasury Constant Maturity Rate",
        "Daily",
        "Percent",
        "Not seasonally adjusted",
        _NOTE_VERIFY,
    ),
    SeriesSpec(
        "FRED:DGS10",
        "10-Year Treasury Constant Maturity Rate",
        "Daily",
        "Percent",
        "Not seasonally adjusted",
        _NOTE_VERIFY
        + ". C14 fallback ^TNX (yfinance) is a price source, not routed here",
    ),
    SeriesSpec(
        "FRED:T10Y2Y",
        "10-Year Minus 2-Year Treasury Constant Maturity Spread",
        "Daily",
        "Percent",
        "Not seasonally adjusted",
        _NOTE_VERIFY,
    ),
    SeriesSpec(
        "FRED:PCEPILFE",
        "Personal Consumption Expenditures Excluding Food and Energy",
        "Monthly",
        "Index 2017=100",
        "Seasonally adjusted",
        _NOTE_VERIFY,
    ),
    SeriesSpec(
        "FRED:T10YIE",
        "10-Year Breakeven Inflation Rate",
        "Daily",
        "Percent",
        "Not seasonally adjusted",
        _NOTE_VERIFY,
    ),
    SeriesSpec(
        "FRED:PAYEMS",
        "All Employees, Total Nonfarm",
        "Monthly",
        "Thousands of Persons",
        "Seasonally adjusted",
        _NOTE_VERIFY,
    ),
    SeriesSpec(
        "FRED:ICSA",
        "Initial Claims",
        "Weekly",
        "Number",
        "Seasonally adjusted",
        _NOTE_VERIFY,
    ),
    SeriesSpec(
        "FRED:INDPRO",
        "Industrial Production: Total Index",
        "Monthly",
        "Index 2017=100",
        "Seasonally adjusted",
        _NOTE_VERIFY,
    ),
    SeriesSpec(
        "FRED:UMCSENT",
        "University of Michigan: Consumer Sentiment",
        "Monthly",
        "Index 1966:Q1=100",
        "Not seasonally adjusted",
        _NOTE_VERIFY,
    ),
    SeriesSpec(
        "FRED:VIXCLS",
        "CBOE Volatility Index: VIX",
        "Daily",
        "Index",
        "Not seasonally adjusted",
        _NOTE_VERIFY,
    ),
    SeriesSpec(
        "FRED:BAMLH0A0HYM2",
        "ICE BofA US High Yield Index Option-Adjusted Spread",
        "Daily",
        "Percent",
        "Not seasonally adjusted",
        _NOTE_VERIFY,
    ),
    SeriesSpec(
        "FRED:DTWEXBGS",
        "Nominal Broad U.S. Dollar Index",
        "Daily",
        "Index Jan 2006=100",
        "Not seasonally adjusted",
        _NOTE_VERIFY,
    ),
    SeriesSpec(
        "FRED:DCOILWTICO",
        "Crude Oil Prices: West Texas Intermediate (WTI)",
        "Daily",
        "Dollars per Barrel",
        "Not seasonally adjusted",
        _NOTE_VERIFY,
    ),
    SeriesSpec(
        "FRED:M2SL",
        "M2",
        "Monthly",
        "Billions of Dollars",
        "Seasonally adjusted",
        _NOTE_VERIFY,
    ),
    SeriesSpec(
        "FRED:RSXFS",
        "Advance Retail Sales: Retail Trade",
        "Monthly",
        "Millions of Dollars",
        "Seasonally adjusted",
        _NOTE_VERIFY,
    ),
    SeriesSpec(
        "BOC:V39079",
        "Target for the Overnight Rate (Bank of Canada policy rate)",
        "Daily",
        "Percent",
        None,
        _NOTE_VERIFY,
    ),
)


class SeriesRegistry(Protocol):
    """Lookup of registered series. Backed by ``econ.series`` or by a seed list."""

    def get(self, series_id: str) -> SeriesSpec | None: ...


class SeedRegistry:
    """In-memory registry built from :data:`SERIES_SEED` (or another list of specs)."""

    def __init__(self, specs: Sequence[SeriesSpec] = SERIES_SEED) -> None:
        self._specs = {spec.id: spec for spec in specs}

    def get(self, series_id: str) -> SeriesSpec | None:
        return self._specs.get(series_id)


def _error(kind: ErrorKind, message: str) -> ProviderError:
    return ProviderError(FACADE_ID, kind, message)


class EconSeries:
    """The economics ``SeriesSource`` facade (D7a).

    ``providers`` maps a series id prefix (``"FRED"``, ``"BOC"``) to an adapter that
    implements :class:`SeriesSource`. A prefix without an adapter returns
    ``Err(UNAVAILABLE)``.
    """

    def __init__(
        self,
        registry: SeriesRegistry,
        providers: Mapping[str, SeriesSource],
    ) -> None:
        self._registry = registry
        self._providers = dict(providers)

    def _route(self, series_id: str) -> tuple[SeriesSource, str] | ProviderError:
        spec = self._registry.get(series_id)
        if spec is None:
            return _error(ErrorKind.NOT_FOUND, f"series not registered: {series_id!r}")
        provider = self._providers.get(spec.prefix)
        if provider is None:
            return _error(
                ErrorKind.UNAVAILABLE, f"no adapter configured for {spec.prefix}"
            )
        return provider, spec.native_id

    def meta(self, series_id: str) -> Result[Sequence[Observation], ProviderError]:
        routed = self._route(series_id)
        if isinstance(routed, ProviderError):
            return Err(routed)
        provider, native = routed
        return provider.meta(native)

    def observations(
        self,
        series_id: str,
        start: date,
        end: date,
        vintage: date | None = None,
    ) -> Result[Sequence[Observation], ProviderError]:
        routed = self._route(series_id)
        if isinstance(routed, ProviderError):
            return Err(routed)
        provider, native = routed
        return provider.observations(native, start, end, vintage)
