"""Configuration for the GIS client, read from environment variables."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlparse

DEFAULT_TIMEOUT_S = 10.0
SUPPORTED_AUTH_MODES = ("none",)  # GIS has no auth today (docs/spec/02-architecture.md)


class GeoConfigError(ValueError):
    """An environment value for the GIS client is invalid."""


@dataclass(frozen=True, slots=True)
class GeoSettings:
    base_url: str | None
    auth_mode: str = "none"
    timeout_s: float = DEFAULT_TIMEOUT_S

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> GeoSettings:
        source = os.environ if env is None else env
        raw_url = source.get("GEO_BASE_URL", "").strip()
        base_url: str | None = None
        if raw_url:
            parsed = urlparse(raw_url)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                raise GeoConfigError("GEO_BASE_URL must be an http(s) URL")
            base_url = raw_url.rstrip("/")

        auth_mode = source.get("GEO_AUTH_MODE", "none").strip() or "none"
        if auth_mode not in SUPPORTED_AUTH_MODES:
            raise GeoConfigError(f"GEO_AUTH_MODE must be one of {SUPPORTED_AUTH_MODES}")

        raw_timeout = source.get("GEO_TIMEOUT_S", "").strip()
        try:
            timeout_s = float(raw_timeout) if raw_timeout else DEFAULT_TIMEOUT_S
        except ValueError as exc:
            raise GeoConfigError("GEO_TIMEOUT_S must be a number of seconds") from exc
        if timeout_s <= 0:
            raise GeoConfigError("GEO_TIMEOUT_S must be positive")

        return cls(base_url=base_url, auth_mode=auth_mode, timeout_s=timeout_s)
