"""Dukascopy throttling (#142): a 429 or 503 defers the day and pauses requests.

urlopen is replaced, so no request leaves the test process.
"""

from __future__ import annotations

import datetime as dt
import urllib.error

import pytest
from forex.fxdata import dukascopy as dk


@pytest.fixture
def requests_seen(monkeypatch, tmp_path):
    seen: list[str] = []
    monkeypatch.setattr(dk, "RAW", tmp_path / "raw")
    monkeypatch.setattr(dk, "THROTTLE", 0.0)
    monkeypatch.setattr(dk, "_cooldown_until", 0.0)
    return seen


def _throttle(code: int):
    def urlopen(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, code, "throttled", None, None)

    return urlopen


@pytest.mark.parametrize("code", [429, 503])
def test_throttled_day_is_deferred_not_failed(monkeypatch, requests_seen, code) -> None:
    monkeypatch.setattr(dk.urllib.request, "urlopen", _throttle(code))
    assert dk.fetch_day(dt.date(2026, 12, 9), log=lambda *_: None) == "deferred"


def test_cooldown_makes_later_days_skip_the_network(monkeypatch, requests_seen) -> None:
    calls = []

    def counting(req, timeout=None):
        calls.append(req.full_url)
        raise urllib.error.HTTPError(req.full_url, 429, "slow down", None, None)

    monkeypatch.setattr(dk.urllib.request, "urlopen", counting)
    first = dk.fetch_day(dt.date(2026, 12, 9), log=lambda *_: None)
    second = dk.fetch_day(dt.date(2026, 12, 10), log=lambda *_: None)
    assert (first, second) == ("deferred", "deferred")
    assert len(calls) == 1


def test_other_errors_still_retry_and_fail(monkeypatch, requests_seen) -> None:
    calls = []

    def flaky(req, timeout=None):
        calls.append(1)
        raise urllib.error.URLError("network down")

    monkeypatch.setattr(dk.urllib.request, "urlopen", flaky)
    monkeypatch.setattr(dk.time, "sleep", lambda s: None)
    # pin the day to the not-final retry budget so the test does not depend on today
    monkeypatch.setattr(dk, "is_final", lambda d: False)
    assert dk.fetch_day(dt.date(2026, 12, 9), log=lambda *_: None) == "failed"
    assert len(calls) == 2
