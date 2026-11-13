"""Input validation, cache bound and rate limit for the web API (roadmap item 10, issue #15).

httpx is not installed in the project venv, so the HTTP tests drive the ASGI app directly.
"""

import asyncio

import pytest
from fastapi import HTTPException

import options_platform.web.app as web
from options_platform.web.app import _cache, _cache_store, _clean_ticker, _rate_hits, app, quote


@pytest.fixture(autouse=True)
def _reset_state():
    _cache.clear()
    _rate_hits.clear()
    yield
    _cache.clear()
    _rate_hits.clear()


def _receiver():
    """One request body, then a disconnect, as a real server sends them."""
    queue = [{"type": "http.request", "body": b"", "more_body": False}, {"type": "http.disconnect"}]

    async def receive():
        return queue.pop(0) if queue else {"type": "http.disconnect"}

    return receive


def _sender(messages: list[dict]):
    async def send(message):
        messages.append(message)

    return send


def _get(path: str, client: str = "203.0.113.7", headers: list[tuple[bytes, bytes]] | None = None):
    """Send one GET through the ASGI app. Returns (status, headers, body bytes)."""
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": headers or [],
        "client": (client, 5555),
        "server": ("testserver", 80),
    }
    messages: list[dict] = []
    asyncio.run(app(scope, _receiver(), _sender(messages)))
    start = messages[0]
    headers = {k.decode().lower(): v.decode() for k, v in start["headers"]}
    body = b"".join(m.get("body", b"") for m in messages[1:])
    return start["status"], headers, body


# ---------------- ticker validation ----------------

@pytest.mark.parametrize("raw, expected", [
    ("AAPL", "AAPL"),
    ("aapl", "AAPL"),
    ("  msft ", "MSFT"),
    ("BRK.B", "BRK.B"),
    ("BF-B", "BF-B"),
    ("BRK2", "BRK2"),
    ("A", "A"),
    ("ABCDEFGHIJ", "ABCDEFGHIJ"),  # 10 characters is the maximum
])
def test_valid_tickers_are_kept_as_before(raw, expected):
    assert _clean_ticker(raw) == expected


@pytest.mark.parametrize("raw", [
    "AAPL?x=1",          # query string
    "AAPL&x=1",
    "AAPL#frag",
    "../../other",       # path traversal
    "..",
    ".",
    "-",
    "AAPL/../MSFT",
    "..%2F..%2Fother",
    "AAPL;rm",
    "AA PL",
    "<script>",
    "AAPL\x00",
    "ÄAPL",              # non-ASCII letters are not in the pattern
    "",
    "1ABC",              # must start with a letter
    "A" * 11,            # too long
])
def test_malicious_or_malformed_tickers_are_rejected(raw):
    with pytest.raises(HTTPException) as exc:
        _clean_ticker(raw)
    assert exc.value.status_code == 400


def test_rejected_ticker_never_reaches_the_terminal_url(monkeypatch):
    # The quote path must fail before any internal URL is built or fetched.
    def boom(*_args, **_kwargs):
        raise AssertionError("internal quote fetch must not run for a rejected ticker")

    monkeypatch.setattr(web, "_quote_from_terminal", boom)
    monkeypatch.setattr(web, "_quote_from_yfinance", boom)
    for raw in ["AAPL?x=1", "../../other"]:
        with pytest.raises(HTTPException) as exc:
            quote(raw)
        assert exc.value.status_code == 400


def test_http_request_with_encoded_query_is_rejected_before_any_fetch(monkeypatch):
    monkeypatch.setattr(web, "_quote_from_terminal", lambda *_: pytest.fail("fetch ran"))
    status, _, body = _get("/api/quote/AAPL%3Fx%3D1")
    assert status == 400
    assert b"ticker must start with a letter" in body


# ---------------- cache bound ----------------

def test_cache_never_exceeds_its_bound(monkeypatch):
    monkeypatch.setattr(web, "CACHE_MAX_ENTRIES", 5)
    for i in range(50):
        _cache_store(f"k{i}", i)
    assert len(_cache) == 5
    # The newest entries survive; the oldest were evicted.
    assert set(_cache) == {f"k{i}" for i in range(45, 50)}


def test_cache_bound_is_the_module_constant():
    assert web.CACHE_MAX_ENTRIES == 512


# ---------------- rate limit ----------------

def test_rate_limit_returns_429_with_retry_after_after_the_limit(monkeypatch):
    monkeypatch.setattr(web, "RATE_LIMIT_REQUESTS", 3)
    monkeypatch.setattr(web, "RATE_LIMIT_WINDOW", 60.0)
    for _ in range(3):
        status, _, _ = _get("/api/health")
        assert status == 200
    status, headers, body = _get("/api/health")
    assert status == 429
    assert int(headers["retry-after"]) >= 1
    assert b"Rate limit" in body and b"3 API requests per 60 s" in body


def test_rate_limit_is_per_client(monkeypatch):
    monkeypatch.setattr(web, "RATE_LIMIT_REQUESTS", 2)
    _get("/api/health", client="198.51.100.1")
    _get("/api/health", client="198.51.100.1")
    assert _get("/api/health", client="198.51.100.1")[0] == 429
    assert _get("/api/health", client="198.51.100.2")[0] == 200


def test_rate_limit_ignores_forwarded_headers(monkeypatch):
    # Spoofable headers must not buy a fresh bucket.
    monkeypatch.setattr(web, "RATE_LIMIT_REQUESTS", 1)
    _get("/api/health", client="198.51.100.9")
    spoofed = [(b"x-forwarded-for", b"10.0.0.1"), (b"cf-connecting-ip", b"10.0.0.2")]
    assert _get("/api/health", client="198.51.100.9", headers=spoofed)[0] == 429


def test_rate_limit_window_expires(monkeypatch):
    monkeypatch.setattr(web, "RATE_LIMIT_REQUESTS", 2)
    monkeypatch.setattr(web, "RATE_LIMIT_WINDOW", 10.0)
    assert web._rate_limit_check("c", 100.0) is None
    assert web._rate_limit_check("c", 101.0) is None
    wait = web._rate_limit_check("c", 102.0)
    assert wait == pytest.approx(8.0)
    assert web._rate_limit_check("c", 110.0) is None  # the first hit has aged out


def test_rate_limit_only_applies_to_api_routes(monkeypatch):
    monkeypatch.setattr(web, "RATE_LIMIT_REQUESTS", 1)
    assert _get("/static/style.css", client="192.0.2.5")[0] == 200
    assert _get("/static/style.css", client="192.0.2.5")[0] == 200
    assert _get("/api/health", client="192.0.2.6")[0] == 200


def test_rate_limit_table_is_bounded(monkeypatch):
    monkeypatch.setattr(web, "RATE_LIMIT_MAX_CLIENTS", 4)
    monkeypatch.setattr(web, "RATE_LIMIT_WINDOW", 60.0)
    for i in range(10):
        web._rate_limit_check(f"client-{i}", 1000.0 + i)
    assert len(_rate_hits) <= 4
    assert "client-9" in _rate_hits


# ---------------- rate limit key: CF-Connecting-IP from a trusted tunnel peer (#35) -------------

import ipaddress  # noqa: E402

from starlette.requests import Request  # noqa: E402


def _request(peer: str, headers: list[tuple[bytes, bytes]] | None = None) -> Request:
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/health",
        "headers": headers or [],
        "client": (peer, 5555),
        "server": ("testserver", 80),
    }
    return Request(scope)


_CF_HEADER = [(b"cf-connecting-ip", b"203.0.113.50")]


def test_untrusted_peer_is_keyed_on_socket_peer_even_with_cf_header(monkeypatch):
    monkeypatch.setattr(web, "TRUSTED_PROXY_NETWORKS", ())
    assert web._client_key(_request("198.51.100.77", _CF_HEADER)) == "198.51.100.77"


def test_trusted_peer_is_keyed_on_cf_connecting_ip(monkeypatch):
    monkeypatch.setattr(
        web, "TRUSTED_PROXY_NETWORKS", (ipaddress.ip_network("127.0.0.1/32"),)
    )
    assert web._client_key(_request("127.0.0.1", _CF_HEADER)) == "203.0.113.50"


def test_trusted_peer_with_an_invalid_cf_header_falls_back_to_the_peer(monkeypatch):
    monkeypatch.setattr(web, "TRUSTED_PROXY_NETWORKS", (ipaddress.ip_network("127.0.0.1/32"),))
    bad = [(b"cf-connecting-ip", b"not-an-address")]
    assert web._client_key(_request("127.0.0.1", bad)) == "127.0.0.1"
    assert web._client_key(_request("127.0.0.1")) == "127.0.0.1"


def test_trusted_peer_cf_header_is_normalised(monkeypatch):
    monkeypatch.setattr(web, "TRUSTED_PROXY_NETWORKS", (ipaddress.ip_network("::1/128"),))
    header = [(b"cf-connecting-ip", b"  2001:DB8::1 ")]
    assert web._client_key(_request("::1", header)) == "2001:db8::1"


def test_trusted_network_ranges_match_addresses_inside_them(monkeypatch):
    monkeypatch.setattr(web, "TRUSTED_PROXY_NETWORKS", (ipaddress.ip_network("10.0.0.0/8"),))
    assert web._client_key(_request("10.1.2.3", _CF_HEADER)) == "203.0.113.50"
    assert web._client_key(_request("11.1.2.3", _CF_HEADER)) == "11.1.2.3"


def test_tunnelled_clients_get_separate_buckets_when_the_tunnel_peer_is_trusted(monkeypatch):
    monkeypatch.setattr(web, "RATE_LIMIT_REQUESTS", 2)
    monkeypatch.setattr(web, "TRUSTED_PROXY_NETWORKS", (ipaddress.ip_network("127.0.0.1/32"),))
    tunnel = "127.0.0.1"
    alice = [(b"cf-connecting-ip", b"198.51.100.1")]
    bob = [(b"cf-connecting-ip", b"198.51.100.2")]
    _get("/api/health", client=tunnel, headers=alice)
    _get("/api/health", client=tunnel, headers=alice)
    assert _get("/api/health", client=tunnel, headers=alice)[0] == 429
    assert _get("/api/health", client=tunnel, headers=bob)[0] == 200


def test_untrusted_direct_client_cannot_buy_a_bucket_with_cf_header(monkeypatch):
    monkeypatch.setattr(web, "RATE_LIMIT_REQUESTS", 1)
    monkeypatch.setattr(web, "TRUSTED_PROXY_NETWORKS", (ipaddress.ip_network("127.0.0.1/32"),))
    _get("/api/health", client="192.0.2.44", headers=[(b"cf-connecting-ip", b"10.9.9.1")])
    again = [(b"cf-connecting-ip", b"10.9.9.2")]
    assert _get("/api/health", client="192.0.2.44", headers=again)[0] == 429

