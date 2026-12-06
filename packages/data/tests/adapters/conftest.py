"""Adapter test configuration."""

import pytest


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "live: hits the real source; run with RUN_LIVE=1"
    )
