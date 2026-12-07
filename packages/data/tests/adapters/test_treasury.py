"""Treasury par curve adapter and zero-curve helper (#78). Recorded responses only."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from platform_data.adapters.treasury import (
    CURVE_ID,
    TENORS,
    TreasuryCurveProvider,
    TreasuryCurveSource,
    parse_feed,
    years_of,
)
from platform_data.provider import (
    ErrorKind,
    Observation,
    Payload,
    Provider,
)
from platform_data.result import Err, Ok, is_err, unwrap, unwrap_err
from platform_data.zero_curve import bootstrap, discount_factor, zero_rate

FIXTURES = Path(__file__).parent / "fixtures" / "treasury"
NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


def _provider(status: int = 200, body: bytes = b"", seen: list | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(status, content=body)

    return TreasuryCurveProvider(
        transport=httpx.MockTransport(handler), clock=lambda: NOW, sleep=lambda s: None
    )


def test_is_a_provider_with_terms_date():
    p = _provider()
    assert isinstance(p, Provider)
    assert p.terms_checked == date(2026, 12, 6)


def test_success_parses_every_tenor_with_provenance():
    seen: list[httpx.Request] = []
    p = _provider(body=(FIXTURES / "par_202611.xml").read_bytes(), seen=seen)
    result = p.fetch({"month": "202611"})
    assert isinstance(result, Ok)
    obs = result.value.values
    assert len(obs) == 3 * len(TENORS)
    ten = next(
        o for o in obs if o.series == "UST_PAR:10Y" and o.as_of == date(2026, 11, 2)
    )
    assert ten.value == Decimal("4.91")
    assert ten.source == "treasury" and ten.retrieved_at == NOW
    assert seen[0].url.params["data"] == "daily_treasury_yield_curve"
    assert seen[0].url.params["field_tdr_date_value_month"] == "202611"


def test_missing_tenor_is_flagged_not_filled():
    body = (
        (FIXTURES / "par_202611.xml")
        .read_bytes()
        .replace(
            b'<d:BC_4MONTH m:type="Edm.Double">4.19</d:BC_4MONTH>',
            b'<d:BC_4MONTH m:type="Edm.Double" m:null="true" />',
        )
    )
    rows = parse_feed(body)
    assert rows[0][1]["4M"] is None
    result = _provider(body=body).fetch({"month": "202611"})
    assert isinstance(result, Ok)
    four = next(o for o in result.value.values if o.series == "UST_PAR:4M")
    assert four.value is None and "missing" in four.flags


@pytest.mark.parametrize(
    "status,kind",
    [
        (404, ErrorKind.NOT_FOUND),
        (429, ErrorKind.RATE_LIMITED),
        (503, ErrorKind.UNAVAILABLE),
        (403, ErrorKind.TERMS),
    ],
)
def test_http_errors_are_classified(status, kind):
    result = _provider(status=status).fetch({"month": "202611"})
    assert isinstance(result, Err) and result.error.kind is kind


@pytest.mark.parametrize(
    "body",
    [
        b"<html>oops",
        b"<rss></rss>",
        b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><x/>',
    ],
)
def test_bad_data(body):
    result = _provider(body=body).fetch({"month": "202611"})
    assert isinstance(result, Err) and result.error.kind is ErrorKind.BAD_DATA


def test_bad_request():
    assert isinstance(_provider().fetch({"month": "2026-11"}), Err)


class FakeFred:
    def __init__(self, value: str | None = "4.0") -> None:
        self.calls: list[dict] = []
        self.value = value

    def fetch(self, request):
        self.calls.append(dict(request))
        d = date.fromisoformat(request["start"])
        v = Decimal(self.value) if self.value else None
        return Ok(
            Payload(values=(Observation("fred", request["series_id"], d, v, NOW),))
        )


def test_curve_source_prefers_treasury_for_the_exact_date():
    src = TreasuryCurveSource(
        _provider(body=(FIXTURES / "par_202611.xml").read_bytes()), FakeFred()
    )
    curve = unwrap(src.curve(CURVE_ID, date(2026, 11, 3)))
    assert {o.as_of for o in curve} == {date(2026, 11, 3)}
    assert all(o.source == "treasury" for o in curve)


def test_curve_source_falls_back_to_fred_with_flag():
    fred = FakeFred()
    src = TreasuryCurveSource(_provider(status=404), fred)
    curve = unwrap(src.curve(CURVE_ID, date(2026, 11, 3)))
    assert curve and all("fallback_fred" in o.flags for o in curve)
    assert {c["series_id"] for c in fred.calls} == {
        f for _, _, f in TENORS.values() if f
    }
    # A date Treasury lacks (e.g. holiday) also goes to FRED rather than another date.
    src2 = TreasuryCurveSource(
        _provider(body=(FIXTURES / "par_202611.xml").read_bytes()), FakeFred()
    )
    curve2 = unwrap(src2.curve(CURVE_ID, date(2026, 11, 11)))
    assert all(o.source == "fred" for o in curve2)


def test_curve_source_without_any_data_returns_not_found_err():
    src = TreasuryCurveSource(_provider(status=404), FakeFred(value=None))
    result = src.curve(CURVE_ID, date(2026, 11, 3))
    assert is_err(result)
    assert unwrap_err(result).kind is ErrorKind.NOT_FOUND


def test_flat_par_curve_bootstraps_to_flat_zero_curve():
    par = {
        years_of(f"UST_PAR:{t}"): Decimal("4")
        for t in ("3M", "6M", "1Y", "2Y", "5Y", "10Y")
    }
    curve = bootstrap(par, date(2026, 11, 2), "treasury")
    expected = 2 * Decimal("1.02").ln()
    for _, z in curve.points:
        assert abs(z - expected) < Decimal("1e-20")


def test_upward_par_curve_and_interpolation_on_exact_dates():
    par = {
        Decimal("0.25"): Decimal("4.0"),
        Decimal("0.5"): Decimal("4.1"),
        Decimal(1): Decimal("4.2"),
        Decimal(2): Decimal("4.5"),
    }
    curve = bootstrap(par, date(2026, 11, 2), "treasury")
    zs = [z for _, z in curve.points]
    assert zs == sorted(zs)  # upward sloping par -> upward zero curve
    z_node, flags = zero_rate(curve, date(2027, 11, 2))  # exactly 1Y ACT/365
    assert z_node == dict(curve.points)[Decimal(1)] and not flags
    z_mid, _ = zero_rate(curve, date(2027, 8, 2))  # 0.75Y
    assert dict(curve.points)[Decimal("0.5")] < z_mid < z_node
    _, far = zero_rate(curve, date(2030, 1, 1))
    assert far == {"extrapolated"}
    df, _ = discount_factor(curve, date(2027, 11, 2))
    assert Decimal("0.95") < df < Decimal("0.96")


def test_bootstrap_matches_the_live_fixture_curve():
    rows = parse_feed((FIXTURES / "par_202611.xml").read_bytes())
    d, par = rows[0]
    curve = bootstrap({TENORS[t][1]: v for t, v in par.items()}, d, "treasury")
    ten = dict(curve.points)[Decimal(10)]
    assert Decimal("0.045") < ten < Decimal("0.052")  # par 4.91% -> zero near it


@pytest.mark.live
def test_live_treasury_month():
    result = TreasuryCurveProvider().fetch({"month": "202611"})
    assert isinstance(result, Ok) and result.value.values
