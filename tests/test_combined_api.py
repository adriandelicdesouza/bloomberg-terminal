import json

from options_platform.web import app as web


def test_combined_endpoint_returns_payload_and_caches(monkeypatch):
    import options_platform.combined as combined

    calls = []

    def fake(ticker, expiry=None, **kwargs):
        calls.append((ticker, expiry, kwargs))
        return {"ticker": ticker, "spot": 63.26, "chart": {"grid": [1.0], "dcf": [1.0]}}

    monkeypatch.setattr(combined, "combined_payload", fake)
    web._cache.clear()
    first = json.loads(web.combined("nflx", None, 500, True, True, 5).body)
    second = json.loads(web.combined("NFLX", None, 500, True, True, 5).body)
    assert first["ticker"] == "NFLX" and first["spot"] == 63.26
    assert second == first and len(calls) == 1


def test_downsampling_keeps_endpoints():
    from options_platform.combined import _down

    x, y = _down(list(range(1000)), list(range(1000)), n=10)
    assert len(x) == 10 and x[0] == 0 and x[-1] == 999