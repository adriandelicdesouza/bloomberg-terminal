"""Typed client for the external GIS service (docs/spec/02-architecture.md, D7b)."""

from .cache import TTLCache
from .client import GeoClient
from .config import GeoConfigError, GeoSettings
from .errors import GeoUnavailable, UnavailableKind

__version__ = "0.0.0"

__all__ = [
    "GeoClient",
    "GeoConfigError",
    "GeoSettings",
    "GeoUnavailable",
    "TTLCache",
    "UnavailableKind",
    "__version__",
]
