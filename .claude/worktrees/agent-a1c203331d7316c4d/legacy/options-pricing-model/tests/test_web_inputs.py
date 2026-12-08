"""Input validation and cache bounds for the web layer (issue #15)."""

import urllib.request
from unittest import mock

import pytest
from fastapi import HTTPException

from options_platform.web import app as web


@pytest.mark.parametrize(
    "bad", ["?x=1", "..", "../../other", "A B", "", "1ABC", "AAPL/..", "A" * 11]
)
def test_invalid_ticker_rejected_before_any_network_call(bad):
    with mock.patch.object(urllib.request, "urlopen") as urlopen:
        with pytest.raises(HTTPException) as exc:
            web._clean_ticker(bad)
    assert exc.value.status_code == 400
    urlopen.assert_not_called()


@pytest.mark.parametrize("good,expected", [("aapl", "AAPL"), ("BRK.B", "BRK.B"), ("BF-B", "BF-B")])
def test_valid_ticker_normalised(good, expected):
    assert web._clean_ticker(good) == expected


def test_quote_endpoint_rejects_traversal_without_calling_terminal():
    with mock.patch.object(urllib.request, "urlopen") as urlopen:
        with pytest.raises(HTTPException):
            web.quote("..%2F..%2Fother")
    urlopen.assert_not_called()


def test_terminal_url_encodes_ticker():
    captured = {}

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b'{"price": 1.0}'

    def fake_urlopen(url, timeout):
        captured["url"] = url
        return _Resp()

    with mock.patch.object(urllib.request, "urlopen", side_effect=fake_urlopen):
        web._quote_from_terminal("A?B")
    assert captured["url"] == "http://127.0.0.1:8080/api/stock/A%3FB"


def test_cache_is_bounded(monkeypatch):
    monkeypatch.setattr(web, "CACHE_MAX_ENTRIES", 5)
    monkeypatch.setattr(web, "_cache", {})
    for i in range(50):
        web._cached(f"k{i}", lambda i=i: i)
    assert len(web._cache) <= 5
    assert web._cached("k49", lambda: "recomputed") == 49  # most recent entry survives


def test_expected_move_note_is_risk_neutral_not_a_frequency():
    # Issue #12: the note must say the band is model-implied and must not claim outcome frequencies.
    from options_platform.web.app import PriceRequest, price

    r = price(PriceRequest(spot=42, strike=40, t=0.5, rate=0.1, vol=0.2, option_type="call"))
    notes = {e["title"]: e["text"] for e in r["explanations"]}
    text = notes["Expected move"]
    assert "risk-neutral" in text
    assert "outcomes should land" not in text
