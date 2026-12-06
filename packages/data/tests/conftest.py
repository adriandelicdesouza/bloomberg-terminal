"""Shared test configuration for packages/data.

``live`` tests call real endpoints. They are skipped unless PLATFORM_LIVE_TESTS=1 is
set, so CI (which runs ``pytest packages/data`` unfiltered) never hits the network.
"""

import os

import pytest


def pytest_configure(config):
    config.addinivalue_line("markers", "live: calls the real network; skipped in CI")


def pytest_collection_modifyitems(config, items):
    if os.environ.get("PLATFORM_LIVE_TESTS") == "1":
        return
    skip = pytest.mark.skip(reason="live test: set PLATFORM_LIVE_TESTS=1 to run")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)
