"""NY Fed adapter tests (issue #79). Recorded responses, MockTransport only."""

from __future__ import annotations

import random
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from platform_data.adapters import nyfed
from platform_data.adapters.nyfed import NyFedAdapter
from platform_data.provider import ErrorKind, Provider
from platform_data.result import Ok, is_err, unwrap, unwrap_err
from platform_data.retry import RetryPolicy

FIXTURES = Path(__file__).parent / "fixtures" / "nyfed"
NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


def _fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def _adapter(
    handler: httpx.MockTransport | None = None,
    handler_fn=None,
    *,
    attempts: int = 1,
) -> NyFedAdapter:
    transport = handler or httpx.MockTransport(handler_fn)
    client = httpx.Client(transport=transport, base_url=nyfed.BASE_URL)
    return NyFedAdapter(
        client,
        retry=RetryPolicy(attempts=attempts, base_delay=0.0),
        clock=lambda: NOW,
        sleep=lambda _s: None,
        rng=random.Random(0),
    )


def _respond(body: bytes, status: int = 200):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, content=body)

    return handler


def _capture(body: bytes, seen: list[httpx.Request]):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=body)

    return handler


# ---------------------------------------------------------------- protocol


def test_adapter_satisfies_provider_protocol() -> None:
    adapter = _adapter(handler_fn=_respond(b"{}"))
    assert isinstance(adapter, Provider)
    assert adapter.id == "nyfed"
    assert adapter.terms_checked == date(2026, 12, 6)
    assert adapter.rate_limit.per_second > 0


def test_terms_metadata_recorded() -> None:
    assert nyfed.TERMS_CHECKED == date(2026, 12, 6)
    assert all(url.startswith("https://") for url in nyfed.TERMS_URLS)


# ---------------------------------------------------------------- success


def test_range_success_parses_sofr_in_ascending_order_with_provenance() -> None:
    seen: list[httpx.Request] = []
    adapter = _adapter(
        httpx.MockTransport(_capture(_fixture("sofr_search_2026-11-20_25.json"), seen))
    )
    values = unwrap(
        adapter.observations("SOFR", date(2026, 11, 20), date(2026, 11, 25))
    )
    assert [o.as_of for o in values] == sorted(o.as_of for o in values)
    first = values[0]
    assert first.source == "nyfed"
    assert first.series == "SOFR"
    assert isinstance(first.value, Decimal)
    assert first.vintage is None
    assert first.retrieved_at == NOW
    assert first.flags == frozenset()
    req = seen[0]
    assert req.url.path == "/api/rates/secured/sofr/search.json"
    assert req.url.params["startDate"] == "2026-11-20"
    assert req.url.params["endDate"] == "2026-11-25"
    assert req.url.params["type"] == "rate"


def test_range_success_effr_uses_unsecured_path() -> None:
    seen: list[httpx.Request] = []
    adapter = _adapter(
        httpx.MockTransport(_capture(_fixture("effr_search_2026-11-20_25.json"), seen))
    )
    values = unwrap(
        adapter.observations("EFFR", date(2026, 11, 20), date(2026, 11, 25))
    )
    assert len(values) > 0
    assert seen[0].url.path == "/api/rates/unsecured/effr/search.json"
    assert all(
        o.value == Decimal("3.88") for o in values if o.as_of == date(2026, 11, 25)
    )


def test_latest_meta_returns_single_observation() -> None:
    body = (
        b'{"refRates":[{"effectiveDate":"2026-12-03","type":"EFFR",'
        b'"percentRate":3.89,"revisionIndicator":""}]}'
    )
    adapter = _adapter(handler_fn=_respond(body))
    (obs,) = unwrap(adapter.meta("EFFR"))
    assert obs.as_of == date(2026, 12, 3)
    assert obs.value == Decimal("3.89")


def test_fetch_returns_ok_payload_with_units_meta() -> None:
    adapter = _adapter(handler_fn=_respond(_fixture("effr_search_2026-11-20_25.json")))
    result = adapter.fetch(
        {"series": "EFFR", "op": "range", "start": "2026-11-20", "end": "2026-11-25"}
    )
    assert isinstance(result, Ok)
    assert result.value.meta["units"] == "percent"
    assert result.value.raw_ref is None


def test_missing_rate_value_is_flagged_not_faked() -> None:
    body = (
        b'{"refRates":[{"effectiveDate":"2026-12-04","type":"SOFR",'
        b'"percentRate":null,"revisionIndicator":""}]}'
    )
    adapter = _adapter(handler_fn=_respond(body))
    (obs,) = unwrap(adapter.observations("SOFR", date(2026, 12, 4), date(2026, 12, 4)))
    assert obs.value is None
    assert "missing" in obs.flags


# ---------------------------------------------------------------- not found


def test_unknown_series_is_not_found_without_request() -> None:
    seen: list[httpx.Request] = []
    adapter = _adapter(httpx.MockTransport(_capture(b"{}", seen)))
    result = adapter.fetch({"series": "BOGUS", "op": "latest"})
    assert is_err(result)
    assert result.error.kind is ErrorKind.NOT_FOUND
    assert seen == []


def test_empty_400_from_api_is_not_found() -> None:
    adapter = _adapter(handler_fn=_respond(_fixture("unknown_series_400.body"), 400))
    result = adapter.fetch({"series": "SOFR", "op": "latest"})
    assert is_err(result)
    assert result.error.kind is ErrorKind.NOT_FOUND
    assert not result.error.retryable


def test_fomc_is_not_found() -> None:
    adapter = _adapter(handler_fn=_respond(b"{}"))
    result = adapter.fomc("2026-12-16")
    assert is_err(result)
    assert unwrap_err(result).kind is ErrorKind.NOT_FOUND


# ---------------------------------------------------------------- rate limit


def test_http_429_is_rate_limited_and_retried_then_succeeds() -> None:
    calls = {"n": 0}
    ok = _fixture("sofr_search_2026-11-20_25.json")

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429)
        return httpx.Response(200, content=ok)

    adapter = _adapter(httpx.MockTransport(handler), attempts=3)
    result = adapter.fetch(
        {"series": "SOFR", "op": "range", "start": "2026-11-20", "end": "2026-11-25"}
    )
    assert isinstance(result, Ok)
    assert calls["n"] == 2


def test_persistent_429_returns_rate_limited_err() -> None:
    adapter = _adapter(handler_fn=_respond(b"", 429), attempts=2)
    result = adapter.fetch({"series": "EFFR", "op": "latest"})
    assert is_err(result)
    assert result.error.kind is ErrorKind.RATE_LIMITED
    assert result.error.retryable


def test_observations_raises_on_rate_limit() -> None:
    adapter = _adapter(handler_fn=_respond(b"", 429), attempts=1)
    result = adapter.observations("EFFR", date(2026, 11, 1), date(2026, 11, 2))
    assert is_err(result)
    assert unwrap_err(result).kind is ErrorKind.RATE_LIMITED


# ---------------------------------------------------------------- bad data


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b'{"unexpected": []}',
        b'{"refRates": "nope"}',
        b'{"refRates":[{"effectiveDate":"2026-13-45","type":"EFFR","percentRate":3}]}',
        b'{"refRates":[{"effectiveDate":"2026-12-01","type":"SOFR","percentRate":3}]}',
        b'{"refRates":[{"effectiveDate":"2026-12-01","type":"EFFR","percentRate":"x"}]}',
        b'{"refRates":[{"effectiveDate":"2026-12-01","type":"EFFR","percentRate":true}]}',
    ],
)
def test_bad_data_is_classified_and_not_retried(body: bytes) -> None:
    seen: list[httpx.Request] = []
    adapter = _adapter(httpx.MockTransport(_capture(body, seen)), attempts=3)
    result = adapter.fetch({"series": "EFFR", "op": "latest"})
    assert is_err(result)
    assert result.error.kind is ErrorKind.BAD_DATA
    assert len(seen) == 1


# ---------------------------------------------------------------- transport / terms


def test_server_error_is_unavailable_and_retried() -> None:
    adapter = _adapter(handler_fn=_respond(b"", 503), attempts=3)
    result = adapter.fetch({"series": "SOFR", "op": "latest"})
    assert is_err(result)
    assert result.error.kind is ErrorKind.UNAVAILABLE


def test_network_error_is_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    adapter = _adapter(httpx.MockTransport(handler), attempts=1)
    result = adapter.fetch({"series": "SOFR", "op": "latest"})
    assert is_err(result)
    assert result.error.kind is ErrorKind.UNAVAILABLE


def test_forbidden_is_terms() -> None:
    adapter = _adapter(handler_fn=_respond(b"", 403), attempts=3)
    result = adapter.fetch({"series": "SOFR", "op": "latest"})
    assert is_err(result)
    assert result.error.kind is ErrorKind.TERMS
    assert not result.error.retryable


def test_invalid_request_is_bad_data_without_request() -> None:
    seen: list[httpx.Request] = []
    adapter = _adapter(httpx.MockTransport(_capture(b"{}", seen)))
    assert is_err(
        adapter.fetch({"series": "EFFR", "op": "range", "start": "x", "end": "y"})
    )
    assert is_err(
        adapter.fetch(
            {
                "series": "EFFR",
                "op": "range",
                "start": "2026-12-02",
                "end": "2026-12-01",
            }
        )
    )
    assert is_err(adapter.fetch({"series": "EFFR", "op": "bogus"}))
    assert seen == []


def test_vintage_request_rejected() -> None:
    adapter = _adapter(handler_fn=_respond(b"{}"))
    result = adapter.observations(
        "EFFR", date(2026, 1, 1), date(2026, 1, 2), vintage=date(2026, 1, 1)
    )
    assert is_err(result)
    assert unwrap_err(result).kind is ErrorKind.BAD_DATA


# ---------------------------------------------------------------- live (skipped in CI)


@pytest.mark.live
def test_live_endpoint_shape() -> None:  # pragma: no cover - opt-in only
    client = httpx.Client(
        base_url=nyfed.BASE_URL, headers={"User-Agent": "platform-data-tests"}
    )
    adapter = NyFedAdapter(client)
    result = adapter.fetch({"series": "EFFR", "op": "latest"})
    assert isinstance(result, Ok)
    assert result.value.values[0].value is not None
