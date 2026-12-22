# ruff: noqa: E501  (long terms notes)
"""Terms status and enablement for the free economics sources (issue #720, D7 / D7a).

A source is enabled only when its terms were verified against the official page and
its rate limit is recorded. Anything else is ``unverified`` and must not be wired into
a live job. The table mirrors ``docs/spec/data-sources.md``; a test keeps the two
consistent.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Status = Literal["verified", "partial", "unverified", "excluded"]


@dataclass(frozen=True)
class SourceStatus:
    source: str
    status: Status
    enabled: bool
    rate_limit: str
    note: str


SOURCE_STATUS: dict[str, SourceStatus] = {
    "fred": SourceStatus(
        "FRED",
        "verified",
        True,
        "documented API limits; key from env or secrets dir",
        "Key expired: owner must supply a new key. Keyless CSV path unaffected.",
    ),
    "boc_valet": SourceStatus(
        "Bank of Canada Valet",
        "verified",
        True,
        "client-side 1 req/s",
        "Public API; adapter already wired in app/worker/econ.py.",
    ),
    "bls": SourceStatus(
        "BLS v2",
        "verified",
        False,
        "500 queries/day with key; 50 series and 20 years per query",
        "Terms page has no use restriction. Built but not wired; enable needs a decision.",
    ),
    "world_bank": SourceStatus(
        "World Bank Indicators",
        "partial",
        False,
        "none published; client 2 req/s",
        "Website terms read; CC BY 4.0 attribution not confirmed on fetched page.",
    ),
    "ecb": SourceStatus(
        "ECB Data Portal",
        "partial",
        False,
        "not stated on the ECB pages checked; client-side limit only",
        "Reuse permitted with attribution (ECB disclaimer page). Downloads page returned 404 "
        "in the 2026-12-22 check, so the endpoint and limit are unconfirmed. Do not enable.",
    ),
    "bea": SourceStatus(
        "BEA API",
        "unverified",
        False,
        "not published on the signup page",
        "Registration key confirmed; the Terms of Service PDF was not readable. Do not enable.",
    ),
    "imf": SourceStatus(
        "IMF",
        "excluded",
        False,
        "n/a",
        "IMF terms prohibit systematic or automated download without written permission. "
        "No adapter is built.",
    ),
}


def is_enabled(source: str) -> bool:
    """True only for a source whose status row is marked enabled."""
    row = SOURCE_STATUS.get(source)
    return bool(row and row.enabled and row.status in {"verified", "partial"})
