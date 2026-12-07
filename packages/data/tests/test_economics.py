# ruff: noqa: E501  (seed metadata and long literals)
"""Economics facade (issue #77): routing, registry gating, vintages and Err handling."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import httpx
import pytest
from platform_data.adapters.boc_valet import BocValetProvider
from platform_data.adapters.fred import FredProvider
from platform_data.economics import (
    SERIES_SEED,
    EconSeries,
    SeedRegistry,
    SeriesSpec,
    split_series_id,
)
from platform_data.interfaces import SeriesSource
from platform_data.provider import ErrorKind, Observation, ProviderError
from platform_data.ratelimit import RateLimit, RateLimiter
from platform_data.result import Err, Ok

NOW = datetime(2026, 12, 7, tzinfo=UTC)
START, END = date(2026, 1, 1), date(2026, 12, 31)
FRED_CSV = b"observation_date,DGS10\n2026-01-02,4.10\n2026-01-05,.\n2026-01-06,4.12\n"


class FakeSource:
    def __init__(self, provider: str = "fake") -> None:
        self.calls: list[tuple] = []
        self.provider = provider

    def meta(self, series_id):
        self.calls.append(("meta", series_id))
        return Ok((Observation(self.provider, series_id, END, Decimal("1"), NOW),))

    def observations(self, series_id, start, end, vintage=None):
        self.calls.append(("observations", series_id, start, end, vintage))
        return Ok(())


def _spec(id_: str) -> SeriesSpec:
    return SeriesSpec(id_, "t", "Daily", "Percent")


def test_split_series_id() -> None:
    assert split_series_id("FRED:DGS10") == ("FRED", "DGS10")
    with pytest.raises(ValueError):
        split_series_id("DGS10")


def test_facade_is_a_series_source() -> None:
    assert isinstance(EconSeries(SeedRegistry(), {}), SeriesSource)


def test_routes_native_id_and_keeps_vintage() -> None:
    fred = FakeSource("fred")
    facade = EconSeries(SeedRegistry([_spec("FRED:DGS10")]), {"FRED": fred})
    facade.observations("FRED:DGS10", START, END, vintage=date(2026, 6, 1))
    facade.meta("FRED:DGS10")
    assert fred.calls == [
        ("observations", "DGS10", START, END, date(2026, 6, 1)),
        ("meta", "DGS10"),
    ]


def test_unregistered_id_is_refused_without_calling_provider() -> None:
    fred = FakeSource()
    facade = EconSeries(SeedRegistry([_spec("FRED:DGS10")]), {"FRED": fred})
    result = facade.observations("FRED:NOPE", START, END)
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.NOT_FOUND
    assert fred.calls == []


def test_missing_adapter_is_unavailable() -> None:
    facade = EconSeries(SeedRegistry([_spec("BOC:V39079")]), {})
    result = facade.meta("BOC:V39079")
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.UNAVAILABLE


def test_seed_registry_covers_c14_and_boc() -> None:
    ids = [s.id for s in SERIES_SEED]
    assert len(ids) == len(set(ids)) == 20
    assert "FRED:DGS10" in ids and "BOC:V39079" in ids
    assert {"FRED:FEDFUNDS", "FRED:RSXFS", "FRED:A191RL1Q225SBEA"} <= set(ids)
    for spec in SERIES_SEED:
        assert spec.source in {"fred", "boc_valet"}
        assert spec.title and spec.frequency and spec.units


def test_facade_over_real_fred_and_boc_adapters() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "fred.stlouisfed.org":
            return httpx.Response(200, content=FRED_CSV)
        return httpx.Response(
            200,
            json={
                "observations": [{"d": "2026-12-01", "V39079": {"v": "2.25"}}],
                "seriesDetail": {},
            },
        )

    limiter = RateLimiter(RateLimit(per_second=1000))
    facade = EconSeries(
        SeedRegistry(),
        {
            "FRED": FredProvider(
                transport=httpx.MockTransport(handler), limiter=limiter
            ),
            "BOC": BocValetProvider(transport=httpx.MockTransport(handler)),
        },
    )
    fred = facade.observations("FRED:DGS10", START, END)
    assert isinstance(fred, Ok)
    assert [o.series for o in fred.value] == ["DGS10"] * 3
    assert fred.value[0].source == "fred"
    assert fred.value[1].value is None  # missing stays missing, never filled

    boc = facade.observations("BOC:V39079", START, END)
    assert isinstance(boc, Ok)
    assert boc.value[-1].value == Decimal("2.25")
    assert boc.value[-1].source == "boc_valet"


def test_vintage_on_boc_returns_err_not_raise() -> None:
    facade = EconSeries(
        SeedRegistry([_spec("BOC:V39079")]),
        {
            "BOC": BocValetProvider(
                transport=httpx.MockTransport(lambda r: httpx.Response(500))
            )
        },
    )
    result = facade.observations("BOC:V39079", START, END, vintage=date(2026, 1, 1))
    assert isinstance(result, Err)
    assert isinstance(result.error, ProviderError)
