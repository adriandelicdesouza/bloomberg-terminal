"""Shared adapter test configuration.

``@pytest.mark.live`` tests hit the real source. They are skipped unless
``PLATFORM_LIVE_TESTS=1`` is set; CI never sets it. This is the only live switch.
"""

from __future__ import annotations

import os

import pytest

LIVE_SWITCH = "PLATFORM_LIVE_TESTS"


def live_enabled() -> bool:
    return os.environ.get(LIVE_SWITCH) == "1"


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "live: hits the real source; run with PLATFORM_LIVE_TESTS=1"
    )


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    if live_enabled():
        return
    skip = pytest.mark.skip(reason="live test; set PLATFORM_LIVE_TESTS=1 to run")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)
