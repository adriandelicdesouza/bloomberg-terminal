"""Kalshi adapter tests. No network: httpx.MockTransport over recorded fixtures.

The single ``live`` test is skipped unless ``PLATFORM_LIVE_TESTS=1`` is set,
so CI never calls the source.
"""

from __future__ import annotations

import json
import os
import random
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from platform_data.adapters.kalshi import (
    BASE_URL,
    RATE_LIMIT,
    TERMS_CHECKED,
    TERMS_URLS,
    KalshiSource,
)
from platform_data.provider import ErrorKind
from platform_data.result import Err, Ok, is_err, unwrap, unwrap_err
from platform_data.retry import RetryPolicy

FIXTURES = Path(__file__).parent / "fixtures" / "kalshi"
NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


def _fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def _source(handler, attempts: int = 1) -> KalshiSource:
    return KalshiSource(
        transport=httpx.MockTransport(handler),
        retry=RetryPolicy(attempts=attempts, base_delay=0.0, max_delay=0.0),
        sleep=lambda _s: None,
        rng=random.Random(0),
        clock=lambda: NOW,
    )


def _respond(body: bytes, status: int = 200):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, content=body)

    return handler


def _calls(seen: list[httpx.Request]):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=_fixture("markets_open_ok.json"))

    return handler


# ---------------------------------------------------------- metadata


def test_provider_metadata_and_terms_record() -> None:
    source = _source(_respond(b"{}"))
    assert source.id == "kalshi"
    assert source.terms_checked == TERMS_CHECKED == date(2026, 12, 6)
    assert source.rate_limit == RATE_LIMIT
    assert all(url.startswith("https://docs.kalshi.com/") for url in TERMS_URLS)
    assert BASE_URL == "https://external-api.kalshi.com/trade-api/v2"


def test_no_trading_or_auth_surface() -> None:
    names = {n for n in dir(KalshiSource) if not n.startswith("_")}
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


def test_markets_success_maps_to_observations_with_provenance() -> None:
    seen: list[httpx.Request] = []
    source = _source(_calls(seen))
    obs = unwrap(source.markets("KXFED"))
    assert len(obs) == 2
    first = obs[0]
    assert first.source == "kalshi"
    assert first.series.startswith("KXMVE")
    assert first.retrieved_at == NOW
    assert first.as_of == date(2026, 12, 9)  # close_time 2026-12-10T01:15Z in UTC
    assert first.value == Decimal("0.0000")
    assert "no_trades" in first.flags
    params = seen[0].url.params
    assert params["status"] == "open"
    assert params["series_ticker"] == "KXFED"
    assert params["limit"] == "1000"


def test_markets_follows_cursor_until_empty() -> None:
    pages = [
        json.dumps(
            {
                "markets": [
                    {
                        "ticker": "A-1",
                        "status": "active",
                        "close_time": "2026-12-10T01:00:00Z",
                        "last_price_dollars": "0.5000",
                        "volume_fp": "3.00",
                    }
                ],
                "cursor": "next",
            }
        ).encode(),
        json.dumps(
            {
                "markets": [
                    {
                        "ticker": "A-2",
                        "status": "active",
                        "close_time": "2026-12-10T01:00:00Z",
                        "last_price_dollars": "0.7000",
                        "volume_fp": "1.00",
                    }
                ],
                "cursor": "",
            }
        ).encode(),
    ]
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, content=pages[len(calls) - 1])

    obs = unwrap(_source(handler).markets("KXFED"))
    assert [o.series for o in obs] == ["A-1", "A-2"]
    assert calls[1].url.params["cursor"] == "next"


def test_prices_success_uses_tickers_filter() -> None:
    seen: list[httpx.Request] = []
    source = _source(_calls(seen))
    obs = unwrap(source.prices(["A-1", "A-2"]))
    assert len(obs) == 2
    assert seen[0].url.params["tickers"] == "A-1,A-2"


def test_fomc_success_reads_event_markets() -> None:
    source = _source(_respond(_fixture("fomc_kxfed_ok.json")))
    obs = unwrap(source.fomc("KXFED-26DEC"))
    assert len(obs) == 2
    assert all(o.series.startswith("KXFED-") for o in obs)
    assert all(isinstance(o.value, Decimal) for o in obs if o.value is not None)


# --------------------------------------------------------- not found


def test_prices_empty_result_is_not_an_error() -> None:
    source = _source(_respond(_fixture("prices_unknown_empty.json")))
    assert unwrap(source.prices(["NOSUCHTICKER-ZZ"])) == ()


def test_fomc_unknown_event_is_not_found() -> None:
    source = _source(_respond(_fixture("prices_unknown_empty.json")))
    result = source.fomc("KXFED-00ZZZ")
    assert is_err(result)
    assert unwrap_err(result).kind is ErrorKind.NOT_FOUND


def test_http_404_maps_to_not_found_without_retry() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(404, content=_fixture("market_not_found.json"))

    result = _source(handler, attempts=3).fetch({"op": "prices", "tickers": "X-1"})
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.NOT_FOUND
    assert len(calls) == 1


# -------------------------------------------------------- rate limited


def test_http_429_is_retried_then_returns_rate_limited() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(429, content=_fixture("rate_limited_429.json"))

    result = _source(handler, attempts=3).fetch({"op": "markets", "series": "KXFED"})
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.RATE_LIMITED
    assert len(calls) == 3


def test_domain_method_returns_rate_limited_err() -> None:
    source = _source(_respond(_fixture("rate_limited_429.json"), status=429))
    result = source.markets("KXFED")
    assert is_err(result)
    assert unwrap_err(result).kind is ErrorKind.RATE_LIMITED


def test_transport_error_is_unavailable_and_retried() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        raise httpx.ConnectError("boom", request=request)

    result = _source(handler, attempts=2).fetch({"op": "markets", "series": "K"})
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.UNAVAILABLE
    assert len(calls) == 2


def test_server_error_is_unavailable() -> None:
    result = _source(_respond(b"oops", status=503)).fetch(
        {"op": "prices", "tickers": "A"}
    )
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.UNAVAILABLE


def test_forbidden_maps_to_terms() -> None:
    result = _source(_respond(b"{}", status=403)).fetch(
        {"op": "prices", "tickers": "A"}
    )
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.TERMS


# ----------------------------------------------------------- bad data


def test_non_json_body_is_bad_data() -> None:
    result = _source(_respond(_fixture("bad_data_html.txt"))).fetch(
        {"op": "prices", "tickers": "A"}
    )
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.BAD_DATA


def test_missing_markets_list_is_bad_data() -> None:
    result = _source(_respond(b'{"cursor": ""}')).fetch(
        {"op": "prices", "tickers": "A"}
    )
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.BAD_DATA


def test_non_numeric_price_is_bad_data_not_zero() -> None:
    body = json.dumps(
        {
            "markets": [
                {
                    "ticker": "A",
                    "status": "active",
                    "close_time": "2026-12-10T01:00:00Z",
                    "last_price_dollars": "n/a",
                    "volume_fp": "1",
                }
            ],
            "cursor": "",
        }
    ).encode()
    result = _source(_respond(body)).fetch({"op": "prices", "tickers": "A"})
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.BAD_DATA


def test_bad_close_time_is_bad_data() -> None:
    body = json.dumps(
        {
            "markets": [
                {
                    "ticker": "A",
                    "status": "active",
                    "close_time": "soon",
                    "last_price_dollars": "0.1",
                    "volume_fp": "1",
                }
            ],
            "cursor": "",
        }
    ).encode()
    result = _source(_respond(body)).fetch({"op": "prices", "tickers": "A"})
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.BAD_DATA


def test_unknown_op_is_bad_data() -> None:
    result = _source(_respond(b"{}")).fetch({"op": "orders"})
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.BAD_DATA


def test_no_request_is_sent_for_unknown_op() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(200, content=b"{}")

    _source(handler).fetch({"op": "place_order"})
    assert calls == []


def test_fetch_success_returns_ok_payload() -> None:
    result = _source(_respond(_fixture("markets_open_ok.json"))).fetch(
        {"op": "markets", "series": "KXFED"}
    )
    assert isinstance(result, Ok)
    assert len(result.value.values) == 2
    assert result.value.raw_ref is None


# --------------------------------------------------------------- live


@pytest.mark.live
@pytest.mark.skipif(
    os.environ.get("PLATFORM_LIVE_TESTS") != "1",
    reason="live test; set PLATFORM_LIVE_TESTS=1 to run",
)
def test_live_public_markets() -> None:
    source = KalshiSource()
    try:
        result = source.fetch({"op": "markets", "series": "KXFED"})
    finally:
        source.close()
    assert isinstance(result, Ok)
    assert result.value.values
