"""Tests for the Damodaran adapter (issue #93). Recorded responses only: MockTransport.

The live test is skipped unless PLATFORM_LIVE_TESTS=1 is set.
"""

from __future__ import annotations

import os
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from platform_data.adapters import damodaran
from platform_data.adapters.damodaran import DamodaranSource
from platform_data.provider import ErrorKind, Provider, RateLimit
from platform_data.ratelimit import RateLimiter
from platform_data.result import Ok, is_err, unwrap, unwrap_err
from platform_data.retry import RetryPolicy

FIX = Path(__file__).parent / "fixtures" / "damodaran"
NOW = datetime(2026, 12, 6, 12, tzinfo=UTC)


def _source(handler, sleeps: list[float] | None = None) -> DamodaranSource:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    limiter = RateLimiter(
        RateLimit(per_second=0.2),
        clock=lambda: 0.0,
        sleep=lambda s: None,
    )
    return DamodaranSource(
        client,
        clock=lambda: NOW,
        limiter=limiter,
        sleep=(sleeps.append if sleeps is not None else (lambda s: None)),
    )


def _serve(body: str, status: int = 200):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, text=body)

    return handler


def _fixture(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


def test_conforms_to_provider_protocol() -> None:
    src = _source(_serve(""))
    assert isinstance(src, Provider)
    assert src.id == "damodaran"
    assert src.terms_checked == date(2026, 12, 6)
    assert damodaran.TERMS_URLS
    assert all(u.startswith("https://") for u in damodaran.TERMS_URLS)


def test_erp_success_from_recorded_page() -> None:
    payload = unwrap(_source(_serve(_fixture("erp_ok.html"))).fetch({"dataset": "erp"}))
    assert payload.meta["dataset_date"] == "2026-01-01"
    assert payload.meta["terms_checked"] == "2026-12-06"
    obs = payload.values
    assert obs and all(o.source == "damodaran" for o in obs)
    assert all(o.retrieved_at == NOW for o in obs)
    first = obs[0]
    assert first.series == "damodaran.erp.implied_fcfe"
    assert first.as_of == date(1960, 12, 31)
    # 1960 has no implied ERP on the recorded page: None and flagged, never faked.
    assert first.value is None and "no_value" in first.flags
    by_year = {o.as_of.year: o for o in obs}
    assert by_year[1961].value == Decimal("0.0292")


def test_industry_betas_success_from_recorded_page() -> None:
    src = _source(_serve(_fixture("industry_betas_ok.html")))
    obs = unwrap(src.fetch({"dataset": "industry_betas"})).values
    levered = [o for o in obs if o.series.startswith("damodaran.beta.levered.")]
    assert len(levered) == 10
    adv = next(o for o in levered if o.series.endswith(".Advertising"))
    assert adv.value == Decimal("1.21")
    assert adv.as_of == date(2026, 1, 1)
    unlev = [o for o in obs if "unlevered_cash_corrected" in o.series]
    assert len(unlev) == 10 and all(o.value is not None for o in unlev)


def test_erp_and_betas_methods_return_observations() -> None:
    assert len(unwrap(_source(_serve(_fixture("erp_ok.html"))).erp())) == 66
    assert (
        len(
            unwrap(_source(_serve(_fixture("industry_betas_ok.html"))).industry_betas())
        )
        == 20
    )


def test_not_found_is_err_and_not_retried() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(404)

    err = unwrap_err(_source(handler).fetch({"dataset": "erp"}))
    assert err.kind is ErrorKind.NOT_FOUND
    assert len(calls) == 1


def test_unknown_dataset_is_not_found() -> None:
    err = unwrap_err(_source(_serve("")).fetch({"dataset": "nope"}))
    assert err.kind is ErrorKind.NOT_FOUND


def test_rate_limited_is_retried_then_succeeds() -> None:
    responses = iter(
        [httpx.Response(429), httpx.Response(200, text=_fixture("erp_ok.html"))]
    )
    sleeps: list[float] = []
    result = _source(lambda req: next(responses), sleeps).fetch({"dataset": "erp"})
    assert not is_err(result)
    assert len(sleeps) == 1


def test_persistent_rate_limit_returns_rate_limited_err() -> None:
    sleeps: list[float] = []
    err = unwrap_err(_source(_serve("", 429), sleeps).fetch({"dataset": "erp"}))
    assert err.kind is ErrorKind.RATE_LIMITED
    assert len(sleeps) == RetryPolicy().attempts - 1


def test_server_error_is_unavailable() -> None:
    err = unwrap_err(_source(_serve("", 503)).fetch({"dataset": "erp"}))
    assert err.kind is ErrorKind.UNAVAILABLE


def test_transport_error_is_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    err = unwrap_err(_source(handler).fetch({"dataset": "erp"}))
    assert err.kind is ErrorKind.UNAVAILABLE


def test_page_without_expected_table_is_bad_data() -> None:
    body = (
        "<html><body><p>Date : January 2026</p>"
        "<table><tr><td>Other</td></tr></table></body></html>"
    )
    err = unwrap_err(_source(_serve(body)).fetch({"dataset": "erp"}))
    assert err.kind is ErrorKind.BAD_DATA


def test_page_without_dataset_date_is_bad_data() -> None:
    body = _fixture("erp_ok.html").replace("Date : January 2026", "")
    err = unwrap_err(_source(_serve(body)).fetch({"dataset": "erp"}))
    assert err.kind is ErrorKind.BAD_DATA
    assert "date" in err.message


def test_non_numeric_cell_is_bad_data_not_a_fake_value() -> None:
    body = _fixture("erp_ok.html").replace(">2.92%</td>", ">about two</td>", 1)
    err = unwrap_err(_source(_serve(body)).fetch({"dataset": "erp"}))
    assert err.kind is ErrorKind.BAD_DATA


def test_missing_column_is_bad_data() -> None:
    body = _fixture("industry_betas_ok.html").replace(
        "Unlevered beta corrected for cash", "Something else"
    )
    err = unwrap_err(_source(_serve(body)).fetch({"dataset": "industry_betas"}))
    assert err.kind is ErrorKind.BAD_DATA


def test_erp_method_returns_err_on_failure() -> None:
    result = _source(_serve("", 404)).erp()
    assert is_err(result)
    assert unwrap_err(result).kind is ErrorKind.NOT_FOUND


@pytest.mark.live
@pytest.mark.skipif(
    os.environ.get("PLATFORM_LIVE_TESTS") != "1",
    reason="live test; set PLATFORM_LIVE_TESTS=1 to run",
)
def test_live_erp_and_betas_reachable() -> None:
    src = DamodaranSource()
    assert isinstance(src.fetch({"dataset": "erp"}), Ok)
    assert isinstance(src.fetch({"dataset": "industry_betas"}), Ok)
