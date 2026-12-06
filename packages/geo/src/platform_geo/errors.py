"""Failure value returned by every GIS call. The client never raises for GIS outages."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

UnavailableKind = Literal[
    "not_configured",  # GEO_BASE_URL is empty
    "unreachable",  # connection refused, DNS failure, reset
    "timeout",  # GEO_TIMEOUT_S exceeded
    "not_found",  # HTTP 404 (unit, event or route does not exist)
    "rejected",  # HTTP 400 or 422 (the request was not accepted)
    "server_error",  # HTTP 5xx
    "http_error",  # any other non-2xx status
    "bad_response",  # 2xx body that is not the expected JSON or bytes
]


@dataclass(frozen=True, slots=True)
class GeoUnavailable:
    """GIS could not answer. The UI shows "GIS unavailable", never substitute data."""

    route: str
    kind: UnavailableKind
    status: int | None = None
    detail: str = ""

    def __bool__(self) -> bool:  # a failure is never truthy, so `if result:` is safe
        return False
