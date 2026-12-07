"""Polymarket adapter tests. No network: httpx.MockTransport over recorded fixtures.

The single ``live`` test is skipped unless PLATFORM_LIVE_TESTS=1 (tests/conftest.py).
"""

from __future__ import annotations

import random
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from platform_data.adapters.polymarket import (
    CLOB_BASE_URL,
    GAMMA_BASE_URL,
    RATE_LIMIT,
    TERMS_CHECKED,
    TERMS_URLS,
    PolymarketSource,
)
from platform_data.provider import ErrorKind
from platform_data.ratelimit import RateLimiter
from platform_data.result import Err, Ok, is_err, unwrap, unwrap_err
from platform_data.retry import RetryPolicy

FIXTURES = Path(__file__).parent / "fixtures" / "polymarket"
NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)


def _fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def _source(handler, attempts: int = 1) -> PolymarketSource:
    def no_sleep(_s: float) -> None:
        return None

    return PolymarketSource(
        transport=httpx.MockTransport(handler),
        retry=RetryPolicy(attempts=attempts, base_delay=0.0, max_delay=0.0),
        limiter=RateLimiter(RATE_LIMIT, sleep=no_sleep),
        sleep=no_sleep,
        rng=random.Random(0),
        clock=lambda: NOW,
    )


def _respond(body: bytes, status: int = 200):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, content=body)

    return handler


def _route(gamma: bytes, clob: bytes, clob_status: int = 200, seen=None):
    """Gamma /markets serves ``gamma`` on page one; CLOB serves ``clob``."""

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if request.url.host == "gamma-api.polymarket.com":
            offset = request.url.params.get("offset", "0")
            body = gamma if offset == "0" else b"[]"
            return httpx.Response(200, content=body)
        return httpx.Response(clob_status, content=clob)

    return handler


# ---------------------------------------------------------- metadata


def test_provider_metadata_and_terms_record() -> None:
    source = _source(_respond(b"[]"))
    assert source.id == "polymarket"
    assert source.terms_checked == TERMS_CHECKED == date(2026, 12, 7)
    assert source.rate_limit == RATE_LIMIT
    assert all(url.startswith("https://") for url in TERMS_URLS)
    assert "polymarket.com/tos" in TERMS_URLS[0]
    assert GAMMA_BASE_URL == "https://gamma-api.polymarket.com"
    assert CLOB_BASE_URL == "https://clob.polymarket.com"


def test_no_trading_or_auth_surface() -> None:
    names = {n for n in dir(PolymarketSource) if not n.startswith("_")}
    assert names == {
        "id",
        "terms_checked",
        "rate_limit",
        "fetch",
        "close",
        "markets",
        "prices",
        "fomc",
    }


# ----------------------------------------------------------- success


def test_markets_filters_by_question_and_keeps_provenance() -> None:
    seen: list[httpx.Request] = []
    source = _source(_route(_fixture("gamma_markets_ok.json"), b"", seen=seen))
    obs = unwrap(source.markets("fed"))
    assert len(obs) == 1
    first = obs[0]
    assert first.source == "polymarket"
    assert first.series == "fed-decision-dec-2026-cut"
    assert first.value == Decimal("0.4200")
    assert first.as_of == date(2026, 12, 16)
    assert first.retrieved_at == NOW
    assert first.flags == frozenset()
    params = seen[0].url.params
    assert params["active"] == "true"
    assert params["closed"] == "false"
    assert params["limit"] == "500"


def test_markets_empty_filter_returns_all_and_flags_no_trades() -> None:
    source = _source(_route(_fixture("gamma_markets_ok.json"), b""))
    obs = unwrap(source.markets(""))
    assert len(obs) == 2
    assert "no_trades" in obs[1].flags


def test_markets_follows_pages_until_short_page() -> None:
    row = (
        '{"question": "Q%d", "slug": "s%d", "endDate": "2026-12-16T19:00:00Z",'
        ' "outcomes": "[\\"Yes\\",\\"No\\"]",'
        ' "outcomePrices": "[\\"0.5\\",\\"0.5\\"]", "volume": "1"}'
    )
    full_page = ("[" + ",".join(row % (i, i) for i in range(500)) + "]").encode()
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        offset = request.url.params["offset"]
        body = full_page if offset == "0" else _fixture("gamma_markets_ok.json")
        return httpx.Response(200, content=body)

    obs = unwrap(_source(handler).markets(""))
    assert len(obs) == 502
    assert [c.url.params["offset"] for c in calls] == ["0", "500"]


def test_prices_success_uses_clob_midpoint() -> None:
    seen: list[httpx.Request] = []
    source = _source(_route(b"[]", _fixture("clob_midpoint_ok.json"), seen=seen))
    obs = unwrap(source.prices(["111"]))
    assert len(obs) == 1
    assert obs[0].series == "111"
    assert obs[0].value == Decimal("0.4250")
    assert obs[0].as_of == date(2026, 12, 7)
    assert seen[0].url.params["token_id"] == "111"


def test_fomc_success_reads_yes_price_of_fed_markets() -> None:
    source = _source(_respond(_fixture("gamma_markets_ok.json")))
    obs = unwrap(source.fomc("December"))
    assert len(obs) == 1
    assert obs[0].value == Decimal("0.4200")


# --------------------------------------------------------- not found


def test_fomc_no_matching_market_is_not_found() -> None:
    source = _source(_respond(_fixture("gamma_markets_ok.json")))
    result = source.fomc("March")
    assert is_err(result)
    assert unwrap_err(result).kind is ErrorKind.NOT_FOUND


def test_clob_unknown_token_404_is_not_found_without_retry() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(404, content=_fixture("clob_not_found.json"))

    result = _source(handler, attempts=3).fetch({"op": "prices", "token_ids": "999"})
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.NOT_FOUND
    assert len(calls) == 1


# -------------------------------------------------------- rate limited


def test_http_429_is_retried_then_returns_rate_limited() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(429, content=b"{}")

    result = _source(handler, attempts=3).fetch({"op": "markets", "filter": ""})
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.RATE_LIMITED
    assert len(calls) == 3


def test_domain_method_returns_rate_limited_err() -> None:
    result = _source(_respond(b"{}", status=429)).markets("")
    assert is_err(result)
    assert unwrap_err(result).kind is ErrorKind.RATE_LIMITED


def test_geoblock_403_maps_to_terms() -> None:
    result = _source(_respond(b"{}", status=403)).fetch(
        {"op": "prices", "token_ids": "111"}
    )
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.TERMS


def test_transport_error_is_unavailable_and_retried() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        raise httpx.ConnectError("boom", request=request)

    result = _source(handler, attempts=2).fetch({"op": "markets", "filter": ""})
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.UNAVAILABLE
    assert len(calls) == 2


def test_server_error_is_unavailable() -> None:
    result = _source(_respond(b"oops", status=503)).markets("")
    assert is_err(result)
    assert unwrap_err(result).kind is ErrorKind.UNAVAILABLE


# ----------------------------------------------------------- bad data


def test_non_json_body_is_bad_data() -> None:
    result = _source(_respond(_fixture("bad_data_html.txt"))).markets("")
    assert is_err(result)
    assert unwrap_err(result).kind is ErrorKind.BAD_DATA


def test_unparseable_midpoint_is_bad_data_not_zero() -> None:
    source = _source(_route(b"[]", _fixture("clob_midpoint_bad.json")))
    result = source.prices(["111"])
    assert is_err(result)
    assert unwrap_err(result).kind is ErrorKind.BAD_DATA


def test_mismatched_outcomes_are_bad_data() -> None:
    result = _source(_respond(_fixture("gamma_markets_bad_outcomes.json"))).fomc(
        "December"
    )
    assert is_err(result)
    assert unwrap_err(result).kind is ErrorKind.BAD_DATA


def test_unknown_op_is_bad_data_and_sends_nothing() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(200, content=b"[]")

    result = _source(handler).fetch({"op": "place_order"})
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.BAD_DATA
    assert calls == []


def test_fetch_success_returns_ok_payload() -> None:
    result = _source(_respond(_fixture("gamma_markets_ok.json"))).fetch(
        {"op": "markets", "filter": "fed"}
    )
    assert isinstance(result, Ok)
    assert len(result.value.values) == 1
    assert result.value.raw_ref is None


# --------------------------------------------------------------- live


@pytest.mark.live
def test_live_public_markets() -> None:
    source = PolymarketSource()
    try:
        result = source.fetch({"op": "markets", "filter": ""})
    finally:
        source.close()
    assert isinstance(result, Ok)
    assert result.value.values
