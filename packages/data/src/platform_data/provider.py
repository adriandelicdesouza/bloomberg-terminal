"""Provider protocol, payloads, provenance and errors (spec 05, "Provider interface").

Every provider in ``packages/data`` implements :class:`Provider`. Engines and pages
never call a provider directly; they go through the domain interfaces in
:mod:`platform_data.interfaces`.

Failures are returned, not raised: :meth:`Provider.fetch` returns
``Err(ProviderError)`` carrying an :class:`ErrorKind` (see :mod:`platform_data.result`).
Retry policy is keyed on that kind (see :mod:`platform_data.retry`).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Protocol, runtime_checkable

from platform_data.result import Err, Ok, Result


class ErrorKind(StrEnum):
    """Why a provider request failed. Spec 05 ``ProviderError.kind``."""

    UNAVAILABLE = "unavailable"  # network error, timeout, HTTP 5xx: transient, retried
    RATE_LIMITED = (
        "rate_limited"  # HTTP 429 or the local limiter refused: transient, retried
    )
    TERMS = "terms"  # source terms forbid this use or access is disabled: never retried
    NOT_FOUND = "not_found"  # unknown series, symbol or CIK: never retried
    BAD_DATA = (
        "bad_data"  # response could not be parsed or failed validation: never retried
    )


RETRYABLE_KINDS: frozenset[ErrorKind] = frozenset(
    {ErrorKind.UNAVAILABLE, ErrorKind.RATE_LIMITED}
)


class ProviderError(Exception):
    """A failed provider request, classified by :class:`ErrorKind`."""

    def __init__(self, provider: str, kind: ErrorKind, message: str) -> None:
        super().__init__(f"{provider}: {kind.value}: {message}")
        self.provider = provider
        self.kind = kind
        self.message = message

    @property
    def retryable(self) -> bool:
        return self.kind in RETRYABLE_KINDS


@dataclass(frozen=True, slots=True)
class RateLimit:
    """Client-side limit enforced per provider. ``per_second`` must be positive."""

    per_second: float

    def __post_init__(self) -> None:
        if self.per_second <= 0:
            raise ValueError("per_second must be positive")


@dataclass(frozen=True, slots=True)
class Observation:
    """One stored value with its provenance.

    ``as_of`` is the date the value describes. ``retrieved_at`` is when we fetched it.
    ``vintage`` is set only for revisable series (ALFRED-style). ``source`` is the
    provider id. ``flags`` holds data-quality flags (spec 05), never silently dropped.
    """

    source: str
    series: str
    as_of: date
    value: Decimal | None  # None means the source reported no value for that date
    retrieved_at: datetime
    vintage: date | None = None
    flags: frozenset[str] = frozenset()
    #: Time of the last trade behind the value, timezone-aware (UTC). Set by sources
    #: that quote per instrument (option contracts, quotes); ``None`` otherwise.
    last_trade_time: datetime | None = None


@dataclass(frozen=True, slots=True)
class Payload:
    """Parsed result of one fetch.

    ``raw_ref`` is the key of the archived raw response
    (see :mod:`platform_data.archive`), or ``None`` when the raw body was not archived.
    """

    values: tuple[Observation, ...]
    raw_ref: str | None = None
    meta: Mapping[str, str] = field(default_factory=dict)


#: A provider request. Adapters document the keys they accept.
Request = Mapping[str, str]


@runtime_checkable
class Provider(Protocol):
    """Contract every adapter implements.

    ``terms_checked`` records when an agent last verified the source's terms, rate
    limits and endpoints (spec 05). Adapter modules repeat the date and URL in their
    docstrings.
    """

    id: str
    terms_checked: date
    rate_limit: RateLimit

    def fetch(self, request: Request) -> Result[Payload, ProviderError]:
        """Return ``Ok(payload)`` or ``Err(ProviderError)``. Never raises for provider
        failures; any internal exception is converted before it reaches the caller."""
        ...


def values_of(
    result: Result[Payload, ProviderError],
) -> Result[tuple[Observation, ...], ProviderError]:
    """Domain-boundary helper: ``Ok`` of the payload values, or the ``Err`` as is.

    Domain interfaces return ``Result[Sequence[T], ProviderError]``. Adapters use this
    to turn a ``fetch`` result into one without raising.
    """
    if isinstance(result, Ok):
        return Ok(result.value.values)
    return Err(result.error)
