"""Tests for the CFTC COT adapter (issue #91). No network: httpx.MockTransport only.

Fixtures under ``fixtures/cftc`` are recorded from the live endpoint on 2026-12-06 and
trimmed only in the sense that they hold the full rows returned for the query. The
rate-limited, forbidden and malformed-body cases are synthetic; they are marked as such
below. The single live test is skipped in CI.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from platform_data.adapters import cftc
from platform_data.adapters.cftc import SERIES_COLUMNS, CftcCotAdapter
from platform_data.archive import RawArchive
from platform_data.provider import ErrorKind, Provider, RateLimit
from platform_data.ratelimit import RateLimiter
from platform_data.result import unwrap, unwrap_err
from platform_data.retry import RetryPolicy, call_with_retry

FIXTURES = Path(__file__).parent / "fixtures" / "cftc"
MARKET = "13874A"  # E-MINI S&P 500, CME
NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


def _fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def _adapter(handler, **kwargs) -> CftcCotAdapter:
    kwargs.setdefault("clock", lambda: NOW)
    kwargs.setdefault(
        "limiter", RateLimiter(RateLimit(per_second=1000), sleep=lambda _: None)
    )
    return CftcCotAdapter(httpx.MockTransport(handler), **kwargs)


def _respond(status: int, body: bytes = b"", **headers: str):
    return lambda request: httpx.Response(status, content=body, headers=headers)


def _success_adapter(**kwargs) -> CftcCotAdapter:
    return _adapter(_respond(200, _fixture("success_two_reports.json")), **kwargs)


# ---------------------------------------------------------------- metadata


def test_adapter_satisfies_provider_protocol() -> None:
    assert isinstance(_success_adapter(), Provider)


def test_terms_metadata_recorded() -> None:
    assert cftc.TERMS_CHECKED == date(2026, 12, 6)
    assert all(url.startswith("https://") for url in cftc.TERMS_URLS)
    assert cftc.RATE_LIMIT.per_second == 1.0
    assert _success_adapter().id == "cftc"


# ---------------------------------------------------------------- success


def test_success_returns_one_observation_per_series_per_report() -> None:
    payload = unwrap(_success_adapter().fetch({"market": MARKET, "weeks": "2"}))
    assert len(payload.values) == 2 * len(SERIES_COLUMNS)
    assert payload.meta["market"] == MARKET
    assert payload.meta["reports"] == "2"


def test_success_values_are_exact_decimals_from_source() -> None:
    payload = unwrap(_success_adapter().fetch({"market": MARKET, "weeks": "2"}))
    latest = {o.series: o for o in payload.values if o.as_of == date(2026, 12, 1)}
    oi = latest[f"cot.{MARKET}.open_interest"]
    assert oi.value == Decimal("2093279")
    assert isinstance(oi.value, Decimal)
    lev_short = latest[f"cot.{MARKET}.lev_money.short"]
    assert lev_short.value == Decimal("430205")


def test_provenance_on_every_observation() -> None:
    payload = unwrap(_success_adapter().fetch({"market": MARKET, "weeks": "2"}))
    assert {o.as_of for o in payload.values} == {date(2026, 12, 1), date(2026, 11, 24)}
    for obs in payload.values:
        assert obs.source == "cftc"
        assert obs.retrieved_at == NOW
        assert obs.vintage is None
        assert obs.series.startswith(f"cot.{MARKET}.")


def test_stale_flag_for_old_reports() -> None:
    old_now = datetime(2027, 2, 1, tzinfo=UTC)
    adapter = _adapter(
        _respond(200, _fixture("success_two_reports.json")), clock=lambda: old_now
    )
    payload = unwrap(adapter.fetch({"market": MARKET}))
    assert all("stale" in o.flags for o in payload.values)


def test_no_stale_flag_for_recent_reports() -> None:
    payload = unwrap(_success_adapter().fetch({"market": MARKET}))
    assert all("stale" not in o.flags for o in payload.values)


def test_missing_source_value_is_none_and_flagged() -> None:
    body = json.loads(_fixture("success_two_reports.json"))
    body[0]["lev_money_positions_short"] = ""
    adapter = _adapter(_respond(200, json.dumps(body).encode()))
    payload = unwrap(adapter.fetch({"market": MARKET}))
    (obs,) = [o for o in payload.values if o.series == f"cot.{MARKET}.lev_money.short"][
        :1
    ]
    assert obs.value is None
    assert "missing" in obs.flags


def test_raw_body_archived_when_archive_given(tmp_path) -> None:
    archive = RawArchive(tmp_path)
    payload = unwrap(_success_adapter(archive=archive).fetch({"market": MARKET}))
    assert payload.raw_ref is not None
    stored = archive.load(payload.raw_ref, _sha(_fixture("success_two_reports.json")))
    assert stored == _fixture("success_two_reports.json")


def test_raw_ref_is_none_without_archive() -> None:
    assert unwrap(_success_adapter().fetch({"market": MARKET})).raw_ref is None


def test_query_parameters_sent() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(request.url.params)
        return httpx.Response(200, content=_fixture("success_two_reports.json"))

    _adapter(handler).fetch({"market": MARKET, "weeks": "2"})
    assert seen["$where"] == f"cftc_contract_market_code='{MARKET}'"
    assert seen["$limit"] == "2"
    assert seen["$order"] == "report_date_as_yyyy_mm_dd DESC"


# ---------------------------------------------------------------- not found


def test_empty_result_is_not_found() -> None:
    adapter = _adapter(_respond(200, _fixture("not_found_empty.json")))
    assert unwrap_err(adapter.fetch({"market": "ZZZZ"})).kind is ErrorKind.NOT_FOUND


def test_missing_dataset_is_not_found() -> None:
    adapter = _adapter(_respond(404, _fixture("not_found_dataset_missing.json")))
    assert unwrap_err(adapter.fetch({"market": MARKET})).kind is ErrorKind.NOT_FOUND


@pytest.mark.parametrize("market", ["", "13874A'; DROP", "lower", "X" * 11])
def test_invalid_market_code_is_not_found_without_network(market: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request expected")

    result = _adapter(handler).fetch({"market": market})
    assert unwrap_err(result).kind is ErrorKind.NOT_FOUND


@pytest.mark.parametrize("weeks", ["0", "53", "many"])
def test_invalid_weeks_is_not_found(weeks: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request expected")

    result = _adapter(handler).fetch({"market": MARKET, "weeks": weeks})
    assert unwrap_err(result).kind is ErrorKind.NOT_FOUND


# ---------------------------------------------------------------- rate limited


def test_http_429_is_rate_limited_and_retryable() -> None:
    # Synthetic: 429 response, no body.
    result = _adapter(_respond(429)).fetch({"market": MARKET})
    error = unwrap_err(result)
    assert error.kind is ErrorKind.RATE_LIMITED
    assert error.retryable


def test_rate_limit_then_success_through_retry() -> None:
    responses = iter(
        [
            httpx.Response(429),
            httpx.Response(200, content=_fixture("success_two_reports.json")),
        ]
    )
    adapter = _adapter(lambda request: next(responses))
    result = call_with_retry(
        lambda: adapter.fetch({"market": MARKET}),
        RetryPolicy(attempts=3),
        sleep=lambda _: None,
    )
    assert unwrap(result).values


def test_local_limiter_spaces_requests() -> None:
    slept: list[float] = []
    clock_now = [100.0]

    def clock() -> float:
        return clock_now[0]

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        clock_now[0] += seconds

    limiter = RateLimiter(RateLimit(per_second=1.0), clock=clock, sleep=sleep)
    adapter = _adapter(
        _respond(200, _fixture("success_two_reports.json")),
        limiter=limiter,
        clock=lambda: NOW,
    )
    adapter.fetch({"market": MARKET})
    adapter.fetch({"market": MARKET})
    assert slept == [pytest.approx(1.0)]


# ---------------------------------------------------------------- other errors


def test_http_403_is_terms() -> None:
    # Synthetic: access refused.
    result = _adapter(_respond(403)).fetch({"market": MARKET})
    error = unwrap_err(result)
    assert error.kind is ErrorKind.TERMS
    assert not error.retryable


@pytest.mark.parametrize("status", [500, 503])
def test_server_errors_are_unavailable(status: int) -> None:
    result = _adapter(_respond(status)).fetch({"market": MARKET})
    assert unwrap_err(result).kind is ErrorKind.UNAVAILABLE


def test_transport_failure_is_unavailable() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    assert unwrap_err(_adapter(boom).fetch({"market": MARKET})).kind is (
        ErrorKind.UNAVAILABLE
    )


# ---------------------------------------------------------------- bad data


def test_non_json_body_is_bad_data() -> None:
    # Synthetic: HTML error page served with 200.
    result = _adapter(_respond(200, b"<html>oops</html>")).fetch({"market": MARKET})
    assert unwrap_err(result).kind is ErrorKind.BAD_DATA


def test_wrong_shape_is_bad_data() -> None:
    result = _adapter(_respond(200, b'{"error": true}')).fetch({"market": MARKET})
    assert unwrap_err(result).kind is ErrorKind.BAD_DATA


def test_non_numeric_value_is_bad_data_not_zero() -> None:
    # Synthetic: one malformed numeric field.
    body = json.loads(_fixture("success_two_reports.json"))
    body[0]["open_interest_all"] = "2,093,279"
    result = _adapter(_respond(200, json.dumps(body).encode())).fetch(
        {"market": MARKET}
    )
    assert unwrap_err(result).kind is ErrorKind.BAD_DATA


def test_malformed_report_date_is_bad_data() -> None:
    body = json.loads(_fixture("success_two_reports.json"))
    body[0]["report_date_as_yyyy_mm_dd"] = "last tuesday"
    result = _adapter(_respond(200, json.dumps(body).encode())).fetch(
        {"market": MARKET}
    )
    assert unwrap_err(result).kind is ErrorKind.BAD_DATA


def test_row_for_other_market_is_bad_data() -> None:
    body = json.loads(_fixture("success_two_reports.json"))
    body[0]["cftc_contract_market_code"] = "099741"
    result = _adapter(_respond(200, json.dumps(body).encode())).fetch(
        {"market": MARKET}
    )
    assert unwrap_err(result).kind is ErrorKind.BAD_DATA


# ---------------------------------------------------------------- helpers


def _sha(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------- live


@pytest.mark.live
def test_live_endpoint_smoke() -> None:
    """One real request to the CFTC endpoint. CI runs with -m "not live"."""
    adapter = CftcCotAdapter(clock=lambda: datetime.now(UTC))
    result = adapter.fetch({"market": MARKET, "weeks": "1"})
    payload = unwrap(result)
    assert payload.values


# ------------------------------------------ domain PositioningSource (D30)


def test_domain_cot_returns_one_row_per_report_date() -> None:
    rows = unwrap(_success_adapter().cot(MARKET))
    assert len(rows) == 2
    assert rows[0].as_of > rows[1].as_of  # newest first, as the endpoint orders them
    assert set(rows[0].positions) == set(SERIES_COLUMNS)
    assert rows[0].market == MARKET and rows[0].source == "cftc"


def test_domain_cot_error_is_returned_not_raised() -> None:
    adapter = _adapter(_respond(200, _fixture("not_found_empty.json")))
    result = adapter.cot(MARKET)
    assert unwrap_err(result).kind is ErrorKind.NOT_FOUND
