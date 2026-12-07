"""Polymarket adapter tests. No network: httpx.MockTransport over recorded fixtures.

The single ``live`` test is skipped unless PLATFORM_LIVE_TESTS=1 (tests/conftest.py).
"""

from __future__ import annotations

import json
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


def _route(gamma: bytes, clob: bytes, clob_status: int = 200, seen=None, events=None):
    """Gamma /markets serves ``gamma`` on page one, /events serves ``events`` (default
    the recorded live fixture); CLOB serves ``clob``."""
    if events is None:
        events = _fixture("fed_events_live.json")

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if request.url.host == "gamma-api.polymarket.com":
            if request.url.path == "/events":
                return httpx.Response(200, content=events)
            offset = request.url.params.get("offset", "0")
            body = gamma if offset == "0" else b"[]"
            return httpx.Response(200, content=body)
        return httpx.Response(clob_status, content=clob)

    return handler


def _events_source(events: bytes) -> PolymarketSource:
    return _source(_route(b"[]", b"{}", events=events))


def _fed_event(events: list, title: str) -> dict:
    return next(e for e in events if e["title"] == title)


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


def test_fomc_success_returns_one_observation_per_outcome() -> None:
    seen: list[httpx.Request] = []
    source = _source(_route(b"[]", b"{}", seen=seen))
    obs = unwrap(source.fomc("December"))
    assert len(obs) == 5
    by_slug = {o.series: o for o in obs}
    cut25 = by_slug[
        "will-the-fed-decrease-interest-rates-by-25-bps-after-the-december-2026-meeting-20260729232808634"
    ]
    assert cut25.value == Decimal("0.0045")
    assert cut25.as_of == date(2026, 12, 9)
    assert cut25.source == "polymarket"
    assert cut25.retrieved_at == NOW
    assert seen[0].url.path == "/events"
    assert seen[0].url.params["tag_slug"] == "fed-rates"
    assert all("january" not in o.series for o in obs)


def test_fomc_ignores_dissent_and_multi_meeting_events() -> None:
    obs = unwrap(_events_source(_fixture("fed_events_live.json")).fomc("December"))
    assert all("dissent" not in o.series for o in obs)
    assert all("next-three" not in o.series for o in obs)


def test_fomc_accepts_year_that_matches_outcome_question() -> None:
    obs = unwrap(_events_source(_fixture("fed_events_live.json")).fomc("December 2026"))
    assert len(obs) == 5


def test_fomc_year_mismatch_is_not_found() -> None:
    result = _events_source(_fixture("fed_events_live.json")).fomc("December 2027")
    assert is_err(result)
    assert unwrap_err(result).kind is ErrorKind.NOT_FOUND


def test_fomc_ambiguous_month_without_year_is_bad_data() -> None:
    events = json.loads(_fixture("fed_events_live.json"))
    january = _fed_event(events, "Fed Decision in January?")
    copy = json.loads(json.dumps(january))
    for market in copy["markets"]:
        market["question"] = market["question"].replace("2027", "2028")
    events.append(copy)
    result = _events_source(json.dumps(events).encode()).fomc("January")
    assert is_err(result)
    assert unwrap_err(result).kind is ErrorKind.BAD_DATA
    assert unwrap(_events_source(json.dumps(events).encode()).fomc("January 2028"))


def test_fomc_bad_meeting_string_is_bad_data() -> None:
    for meeting in ("", "Smarch", "2026"):
        result = _events_source(_fixture("fed_events_live.json")).fomc(meeting)
        assert is_err(result), meeting
        assert unwrap_err(result).kind is ErrorKind.BAD_DATA


def test_fomc_no_matching_event_is_not_found() -> None:
    source = _events_source(_fixture("fed_events_live.json"))
    result = source.fomc("March 2026")
    assert is_err(result)
    assert unwrap_err(result).kind is ErrorKind.NOT_FOUND


# --------------------------------------------------------- not found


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


def test_event_outcome_without_yes_is_bad_data() -> None:
    events = json.loads(_fixture("fed_events_live.json"))
    december = _fed_event(events, "Fed Decision in December?")
    december["markets"][0]["outcomes"] = '["Up", "Down"]'
    result = _events_source(json.dumps(events).encode()).fomc("December")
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
def test_live_fomc_december_events() -> None:
    source = PolymarketSource()
    try:
        result = source.fomc("December")
    finally:
        source.close()
    assert isinstance(result, Ok)
    assert result.value
    assert all(o.series.startswith("will-") for o in result.value)


@pytest.mark.live
def test_live_public_markets() -> None:
    source = PolymarketSource()
    try:
        result = source.fetch({"op": "markets", "filter": ""})
    finally:
        source.close()
    assert isinstance(result, Ok)
    assert result.value.values
