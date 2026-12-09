"""FX daily rates against USD (#97, D4, spec 05 ``FxRateSource``).

Primary: FRED H.10 spot series, served by
:class:`~platform_data.adapters.fred.FredProvider`.
Fallback: yfinance ``<BASE>USD=X`` pairs, served by a ``PriceSource``
(the yfinance adapter).

Quote direction. Every returned Observation is quoted as ``quote units per 1 base``.
The pair is ``base``/``quote`` with ``quote`` = USD for the platform's stored rates,
so a rate always reads as USD per one unit of ``base``. FRED H.10 publishes two
directions:

- ``DEXCAUS`` (CAD per USD) and ``DEXJPUS`` (JPY per USD) are quoted per USD, so
  they are inverted (``1 / value``) to give USD per CAD and USD per JPY.
- ``DEXUSEU`` (USD per EUR) is already USD per unit and is used as is.

The series list is limited to the directions verified on fred.stlouisfed.org on
2026-12-07. Other currencies are added only after their direction is checked.

Missing FRED values (holidays) stay ``value=None`` with the ``missing`` flag. They
are never filled from yfinance per day. Only a whole-request FRED failure (``Err``)
triggers the yfinance fallback, and the returned Observations keep
``source="yfinance"``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from platform_data.adapters.fred import TERMS_CHECKED as FRED_TERMS_CHECKED
from platform_data.adapters.fred import FredProvider
from platform_data.adapters.yf import TERMS_CHECKED as YF_TERMS_CHECKED
from platform_data.interfaces import PriceSource
from platform_data.provider import ErrorKind, Observation, ProviderError
from platform_data.result import Err, Ok, Result

PROVIDER_ID = "fx"
QUOTE = "USD"


# Terms: FRED H.10 (primary, checked with the FRED adapter) and yfinance for the
# fallback (checked with the yf adapter). The older of the two dates is recorded here.
TERMS_CHECKED = min(FRED_TERMS_CHECKED, YF_TERMS_CHECKED)


@dataclass(frozen=True, slots=True)
class FredFxSeries:
    """One FRED H.10 series. ``quoted_per_usd`` is True when the series is units of
    the currency per one USD (so it must be inverted to get USD per unit)."""

    series_id: str
    quoted_per_usd: bool


FRED_FX_SERIES: Mapping[str, FredFxSeries] = {
    "CAD": FredFxSeries("DEXCAUS", quoted_per_usd=True),
    "EUR": FredFxSeries("DEXUSEU", quoted_per_usd=False),
    "JPY": FredFxSeries("DEXJPUS", quoted_per_usd=True),
}


def yf_symbol(base: str) -> str:
    """yfinance symbol for USD per one unit of ``base``, e.g. ``EURUSD=X``."""
    return f"{base}{QUOTE}=X"


class FxDailySource:
    """``FxRateSource`` (spec 05): FRED H.10 first, yfinance as fallback.

    ``daily(base, quote, start, end)`` returns Observations with ``series`` set to the
    pair (``CADUSD``) and ``value`` in quote units per one base. Only ``quote="USD"`` is
    supported, because the platform stores every rate against USD. Failures come back as
    ``Err(ProviderError)``. The method never raises.
    """

    id = PROVIDER_ID

    def __init__(
        self,
        *,
        fred: FredProvider,
        fallback: PriceSource,
        series: Mapping[str, FredFxSeries] = FRED_FX_SERIES,
    ) -> None:
        self._fred = fred
        self._fallback = fallback
        self._series = series

    def daily(
        self, base: str, quote: str, start: date, end: date
    ) -> Result[Sequence[Observation], ProviderError]:
        if quote != QUOTE:
            return Err(
                _err(ErrorKind.NOT_FOUND, f"only {QUOTE}-quoted rates are stored")
            )
        if base == QUOTE:
            return Err(_err(ErrorKind.BAD_DATA, "USD needs no rate"))
        spec = self._series.get(base)
        if spec is None:
            return Err(_err(ErrorKind.NOT_FOUND, f"no FX series for {base!r}"))
        if end < start:
            return Err(_err(ErrorKind.BAD_DATA, "end before start"))

        pair = f"{base}{quote}"
        fred_result = self._fred.observations(spec.series_id, start, end)
        if isinstance(fred_result, Ok):
            return Ok(
                tuple(
                    _rewrap_fred(o, pair, spec.quoted_per_usd)
                    for o in fred_result.value
                )
            )

        # FRED failed as a whole. Fall back to yfinance, keeping its own provenance.
        fallback_result = self._fallback.daily(yf_symbol(base), start, end)
        if isinstance(fallback_result, Err):
            return fallback_result
        return Ok(tuple(_rewrap_yf(o, pair) for o in fallback_result.value))


def _rewrap_fred(obs: Observation, pair: str, quoted_per_usd: bool) -> Observation:
    value = obs.value
    if value is not None and quoted_per_usd:
        value = Decimal(1) / value
    return Observation(
        source=obs.source,
        series=pair,
        as_of=obs.as_of,
        value=value,
        retrieved_at=obs.retrieved_at,
        vintage=obs.vintage,
        flags=obs.flags,
    )


def _rewrap_yf(obs: Observation, pair: str) -> Observation:
    return Observation(
        source=obs.source,
        series=pair,
        as_of=obs.as_of,
        value=obs.value,
        retrieved_at=obs.retrieved_at,
        vintage=obs.vintage,
        flags=obs.flags,
    )


def _err(kind: ErrorKind, message: str) -> ProviderError:
    return ProviderError(PROVIDER_ID, kind, message)


__all__ = [
    "FRED_FX_SERIES",
    "FredFxSeries",
    "FxDailySource",
    "yf_symbol",
]
