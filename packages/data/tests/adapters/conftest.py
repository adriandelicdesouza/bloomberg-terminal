"""Shared adapter test configuration.

``@pytest.mark.live`` tests hit the real source. They are skipped unless
``PLATFORM_LIVE_TESTS=1`` is set; CI never sets it. Individual adapters may
also check their own legacy switch (for example ``RUN_LIVE_TESTS``,
``KALSHI_LIVE``, ``LIVE_NEWS``); those are accepted here too so nothing that
used to run stops running.
"""

from __future__ import annotations

import os

import pytest

LIVE_SWITCHES = (
    "PLATFORM_LIVE_TESTS",
    "RUN_LIVE_TESTS",
    "RUN_LIVE",
    "PLATFORM_LIVE",
    "PLATFORM_DATA_LIVE",
    "ATL_MPT_LIVE",
    "KALSHI_LIVE",
    "LIVE_NEWS",
)


def live_enabled() -> bool:
    return any(os.environ.get(name) == "1" for name in LIVE_SWITCHES)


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
