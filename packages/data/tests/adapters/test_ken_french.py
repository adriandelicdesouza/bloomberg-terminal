"""Tests for the Ken French adapter (issue #92). No network: httpx.MockTransport only.

Fixtures under ``fixtures/ken_french`` are trimmed copies of real library files
(ff3 monthly, fetched 2026-12-06), with the layout kept intact.
"""

from __future__ import annotations

import os
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from platform_data.adapters import ken_french
from platform_data.adapters.ken_french import (
    KenFrenchProvider,
    parse_csv,
)
from platform_data.archive import RawArchive
from platform_data.provider import ErrorKind, RateLimit
from platform_data.result import Ok, unwrap, unwrap_err
from platform_data.retry import RetryPolicy, call_with_retry

FIXTURES = Path(__file__).parent / "fixtures" / "ken_french"
NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
MONTHLY = {"model": "ff3", "freq": "monthly"}
DAILY = {"model": "ff3", "freq": "daily"}


def _provider(handler, archive: RawArchive | None = None) -> KenFrenchProvider:
    client = httpx.Client(
        base_url=ken_french.BASE_URL,
        transport=httpx.MockTransport(handler),
    )
    return KenFrenchProvider(client=client, archive=archive, clock=lambda: NOW)


def _serve(name: str):
    body = (FIXTURES / name).read_bytes()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body)

    return handler


def _status(code: int, **kwargs):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(code, **kwargs)

    return handler


def _raise(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("boom", request=request)


# ---------------------------------------------------------------- metadata


def test_terms_metadata_recorded() -> None:
    provider = _provider(_status(200))
    assert provider.id == "ken_french"
    assert provider.terms_checked == date(2026, 12, 6)
    assert ken_french.TERMS_URLS[0].startswith("https://mba.tuck.dartmouth.edu/")
    assert isinstance(provider.rate_limit, RateLimit)
    assert provider.rate_limit.per_second > 0


# ---------------------------------------------------------------- success


def test_monthly_success_returns_observations_with_provenance() -> None:
    result = _provider(_serve("ff3_monthly.zip")).fetch(MONTHLY)
    payload = unwrap(result)
    assert len(payload.values) == 5 * 4  # five months, four columns
    assert payload.raw_ref is None
    assert payload.meta["units"] == "percent"

    first = payload.values[0]
    assert first.source == "ken_french"
    assert first.series == "ff3_monthly.Mkt-RF"
    assert first.as_of == date(1926, 7, 31)  # month end
    assert first.value == Decimal("2.89")
    assert first.retrieved_at == NOW
    assert first.vintage is None
    assert first.flags == frozenset()


def test_missing_marker_becomes_none_with_flag() -> None:
    payload = unwrap(_provider(_serve("ff3_monthly.zip")).fetch(MONTHLY))
    missing = [
        o
        for o in payload.values
        if o.as_of == date(1926, 10, 31) and o.series == "ff3_monthly.SMB"
    ]
    assert len(missing) == 1
    assert missing[0].value is None
    assert missing[0].flags == frozenset({"missing"})


def test_annual_block_is_ignored() -> None:
    payload = unwrap(_provider(_serve("ff3_monthly.zip")).fetch(MONTHLY))
    assert all(o.as_of.month != 12 or o.as_of.year != 1926 for o in payload.values)
    assert len({o.as_of for o in payload.values}) == 5


def test_daily_success_uses_trading_day_dates() -> None:
    payload = unwrap(_provider(_serve("ff3_daily.zip")).fetch(DAILY))
    dates = sorted({o.as_of for o in payload.values})
    assert dates == [date(1926, 7, 1), date(1926, 7, 2), date(1926, 7, 6)]
    rf = [o for o in payload.values if o.series == "ff3_daily.RF"]
    assert [o.value for o in rf] == [Decimal("0.01")] * 3


def test_archive_stores_raw_body_and_sets_raw_ref(tmp_path: Path) -> None:
    archive = RawArchive(tmp_path)
    payload = unwrap(
        _provider(_serve("ff3_monthly.zip"), archive=archive).fetch(MONTHLY)
    )
    assert payload.raw_ref is not None
    assert payload.raw_ref.startswith("ken_french/")
    assert (tmp_path / payload.raw_ref).exists()


# ---------------------------------------------------------------- errors


def test_unknown_model_is_not_found_without_network() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request should be made")

    error = unwrap_err(_provider(handler).fetch({"model": "xx", "freq": "monthly"}))
    assert error.kind is ErrorKind.NOT_FOUND
    assert not error.retryable


def test_http_404_is_not_found() -> None:
    error = unwrap_err(_provider(_status(404)).fetch(MONTHLY))
    assert error.kind is ErrorKind.NOT_FOUND
    assert not error.retryable


def test_http_429_is_rate_limited_and_retryable() -> None:
    error = unwrap_err(_provider(_status(429)).fetch(MONTHLY))
    assert error.kind is ErrorKind.RATE_LIMITED
    assert error.retryable


def test_http_5xx_is_unavailable() -> None:
    error = unwrap_err(_provider(_status(503)).fetch(MONTHLY))
    assert error.kind is ErrorKind.UNAVAILABLE
    assert error.retryable


def test_network_error_is_unavailable() -> None:
    error = unwrap_err(_provider(_raise).fetch(MONTHLY))
    assert error.kind is ErrorKind.UNAVAILABLE


def test_bad_zip_is_bad_data() -> None:
    error = unwrap_err(
        _provider(_status(200, content=b"<html>oops</html>")).fetch(MONTHLY)
    )
    assert error.kind is ErrorKind.BAD_DATA
    assert not error.retryable


def test_non_numeric_value_is_bad_data() -> None:
    error = unwrap_err(_provider(_serve("bad_data.zip")).fetch(MONTHLY))
    assert error.kind is ErrorKind.BAD_DATA


def test_rate_limited_then_success_retries_through_call_with_retry() -> None:
    body = (FIXTURES / "ff3_monthly.zip").read_bytes()
    responses = [httpx.Response(429), httpx.Response(200, content=body)]
    provider = _provider(lambda request: responses.pop(0))
    result = call_with_retry(
        lambda: provider.fetch(MONTHLY),
        RetryPolicy(attempts=3, base_delay=0.0),
        sleep=lambda _: None,
    )
    assert isinstance(result, Ok)


# ---------------------------------------------------------------- parser


def test_parse_csv_month_end_for_leap_february() -> None:
    text = ",Mkt-RF\n197602,   1.00\n\n"
    _, rows = parse_csv(text, "monthly")
    assert rows[0][0] == date(1976, 2, 29)


def test_parse_csv_rejects_empty_block() -> None:
    with pytest.raises(ValueError):
        parse_csv("no header here\n", "monthly")


def test_parse_csv_rejects_bad_month() -> None:
    with pytest.raises(ValueError):
        parse_csv(",Mkt-RF\n192613,   1.00\n", "monthly")


# ---------------------------------------------------------------- live


@pytest.mark.live
@pytest.mark.skipif(
    os.environ.get("PLATFORM_LIVE_TESTS") != "1",
    reason="live test: set PLATFORM_LIVE_TESTS=1 to hit the Ken French library",
)
def test_live_monthly_factors() -> None:
    result = KenFrenchProvider().fetch(MONTHLY)
    assert isinstance(result, Ok)
    assert any(o.series == "ff3_monthly.Mkt-RF" for o in result.value.values)


# ------------------------------------------ domain FactorSource (D30)


def test_domain_factors_returns_observations() -> None:
    rows = unwrap(_provider(_serve("ff3_monthly.zip")).factors("ff3", "monthly"))
    assert rows and all(o.series.startswith("ff3_monthly.") for o in rows)


def test_domain_factors_bad_zip_is_err_bad_data() -> None:
    result = _provider(_serve("bad_data.zip")).factors("ff3", "monthly")
    assert unwrap_err(result).kind is ErrorKind.BAD_DATA
