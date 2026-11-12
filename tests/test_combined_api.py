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


def test_downsampling_keeps_endpoints():
    from options_platform.combined import _down

    x, y = _down(list(range(1000)), list(range(1000)), n=10)
    assert len(x) == 10 and x[0] == 0 and x[-1] == 999