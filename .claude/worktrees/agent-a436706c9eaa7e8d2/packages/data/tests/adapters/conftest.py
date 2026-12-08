"""Shared config for adapter tests: registers the ``live`` marker (skipped in CI)."""

from __future__ import annotations

import pytest


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "live: hits the real source; skipped unless PLATFORM_LIVE=1"
    )
