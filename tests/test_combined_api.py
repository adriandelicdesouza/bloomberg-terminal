import json
import threading
import time

import pytest

from options_platform.web import app as web


def _poll(call, limit=200):
    for _ in range(limit):
        r = call()
        if r.status_code != 202:
            return r
        time.sleep(0.02)
    raise AssertionError("job never finished")


def test_combined_runs_in_background_then_caches(monkeypatch):
    import options_platform.combined as combined

    calls = []
    gate = threading.Event()

    def fake(ticker, expiry=None, **kwargs):
        calls.append((ticker, expiry, kwargs))
        gate.wait(5)
        return {"ticker": ticker, "spot": 63.26, "chart": {"grid": [1.0], "dcf": [1.0]}}

    monkeypatch.setattr(combined, "combined_payload", fake)
    monkeypatch.setattr(web, "COMBINED_WAIT_SECONDS", 0.05)
    web._cache.clear()
    web._combined_jobs.clear()
    first = web.combined("nflx", None, 500, True, True, 5)
    assert first.status_code == 202  # still computing, so the page is told to poll
    gate.set()
    done = _poll(lambda: web.combined("NFLX", None, 500, True, True, 5))
    assert done.status_code == 200
    body = json.loads(done.body)
    assert body["ticker"] == "NFLX" and body["spot"] == 63.26
    again = json.loads(web.combined("NFLX", None, 500, True, True, 5).body)
    assert again == body and len(calls) == 1


def test_combined_job_error_is_reraised_for_the_poller(monkeypatch):
    import options_platform.combined as combined

    def fake(ticker, expiry=None, **kwargs):
        raise ValueError("no spot or option expiry for ZZZZ")

    monkeypatch.setattr(combined, "combined_payload", fake)
    web._cache.clear()
    web._combined_jobs.clear()
    with pytest.raises(ValueError):
        _poll(lambda: web.combined("ZZZZ", None, 500, True, True, 5))


def test_slow_job_returns_running_status_with_key_and_the_result_after_polling(monkeypatch):
    import options_platform.combined as combined

    gate = threading.Event()

    def fake(ticker, expiry=None, **kwargs):
        gate.wait(5)
        return {"ticker": ticker, "spot": 1.0}

    monkeypatch.setattr(combined, "combined_payload", fake)
    monkeypatch.setattr(web, "COMBINED_WAIT_SECONDS", 0.05)
    web._cache.clear()
    web._combined_jobs.clear()
    first = web.combined("NFLX", None, 500, True, True, 5)
    body = json.loads(first.body)
    assert first.status_code == 202
    assert body["status"] == "running" and body["key"].startswith("combined|NFLX|")
    assert "detail" in body
    gate.set()
    done = _poll(lambda: web.combined("NFLX", None, 500, True, True, 5))
    assert done.status_code == 200 and json.loads(done.body) == {"ticker": "NFLX", "spot": 1.0}


def test_fast_job_returns_the_payload_directly_not_202(monkeypatch):
    import options_platform.combined as combined

    monkeypatch.setattr(
        combined, "combined_payload", lambda ticker, expiry=None, **kw: {"ticker": ticker}
    )
    monkeypatch.setattr(web, "COMBINED_WAIT_SECONDS", 2.0)
    web._cache.clear()
    web._combined_jobs.clear()
    r = web.combined("AAPL", None, 500, True, True, 5)
    assert r.status_code == 200 and json.loads(r.body) == {"ticker": "AAPL"}
    assert web._combined_jobs == {}


def test_directions_default_and_override_are_part_of_the_cache_key(monkeypatch):
    import options_platform.combined as combined

    seen = []

    def fake(ticker, expiry=None, **kwargs):
        seen.append(kwargs["directions"])
        return {"ticker": ticker}

    monkeypatch.setattr(combined, "combined_payload", fake)
    monkeypatch.setattr(web, "COMBINED_WAIT_SECONDS", 2.0)
    web._cache.clear()
    web._combined_jobs.clear()
    web.combined("MSFT", None, 500, True, True, 5)  # directions omitted: the cheap default
    web.combined("MSFT", None, 500, True, True, 5, 250)  # explicit override: a separate cache entry
    assert seen == [combined.DEFAULT_DIRECTIONS, 250]
    assert len(web._cache) == 2


def test_downsampling_keeps_endpoints():
    from options_platform.combined import _down

    x, y = _down(list(range(1000)), list(range(1000)), n=10)
    assert len(x) == 10 and x[0] == 0 and x[-1] == 999
