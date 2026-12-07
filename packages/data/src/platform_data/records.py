"""Typed records returned by the domain interfaces (see platform_data.interfaces).

Numeric series use :class:`~platform_data.provider.Observation`. The records here hold
data that does not fit a Decimal value: headline text, identifier mappings and COT
positioning reports. Each carries its provenance (source, retrieval time, as-of date).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal


@dataclass(frozen=True, slots=True)
class Headline:
    """One headline with provenance. No article body."""

    provider: str
    source: str
    title: str
    link: str
    published: datetime  # timezone-aware, UTC
    retrieved_at: datetime  # timezone-aware, UTC


@dataclass(frozen=True, slots=True)
class FigiMatch:
    """One instrument returned by OpenFIGI for a mapping job."""

    figi: str
    name: str | None
    ticker: str | None
    exch_code: str | None
    composite_figi: str | None
    share_class_figi: str | None
    security_type: str | None
    market_sector: str | None


@dataclass(frozen=True, slots=True)
class FigiMapping:
    """Provenance-carrying result for one requested identifier.

    ``matches`` is empty when OpenFIGI found nothing or returned a per-job error;
    ``flags`` says which. ``as_of`` is the retrieval date, because the mapping has no
    value date. ``retrieved_at`` is the UTC time of the request.
    """

    source: str
    id_type: str
    id_value: str
    as_of: date
    retrieved_at: datetime
    matches: tuple[FigiMatch, ...] = ()
    flags: frozenset[str] = field(default_factory=frozenset)

    @property
    def figi(self) -> str | None:
        """The first match's FIGI, or ``None`` when unmapped."""
        return self.matches[0].figi if self.matches else None


@dataclass(frozen=True, slots=True)
class CotRow:
    """One weekly Commitments of Traders report for one market.

    ``positions`` maps a series key (for example ``lev_money.long``, see the CFTC
    adapter) to its value. A missing source value is ``None`` and carries the
    ``missing`` flag in ``flags``. ``as_of`` is the report's Tuesday.
    """

    source: str
    market: str
    as_of: date
    retrieved_at: datetime
    positions: Mapping[str, Decimal | None]
    flags: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class Holding13F:
    """One 13F information-table line: one filer's position in one CUSIP.

    Source: SEC quarterly Form 13F data sets (D36). ``value`` is the VALUE column as
    reported; its unit is an open point (see the 13F adapter docstring) and is flagged
    ``value_unit_unverified``. ``period`` is the report period (PERIODOFREPORT) and
    ``filed`` the filing date. Amendments are kept and flagged ``amendment``.
    """

    source: str
    cusip: str
    instrument: str
    filer_cik: str
    filer_name: str | None
    accession: str
    form_type: str
    period: date
    filed: date
    shares: Decimal | None
    shares_type: str | None
    put_call: str | None
    value: Decimal | None
    source_url: str
    retrieved_at: datetime
    flags: frozenset[str] = frozenset()
