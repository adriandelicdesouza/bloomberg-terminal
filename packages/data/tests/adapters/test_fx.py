"""FX daily adapter tests (#97). No network: fakes stand in for FRED and yfinance."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal

from platform_data.adapters.fx import FxDailySource, yf_symbol
from platform_data.interfaces import FxRateSource
from platform_data.provider import ErrorKind, Observation, ProviderError
from platform_data.result import Err, Ok, is_err, unwrap, unwrap_err

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
START = date(2026, 11, 20)
END = date(2026, 11, 23)


def _obs(source: str, series: str, day: date, value: str | None) -> Observation:
    flags = frozenset({"missing"}) if value is None else frozenset()
    return Observation(
        source=source,
        series=series,
        as_of=day,
        value=None if value is None else Decimal(value),
        retrieved_at=NOW,
        flags=flags,
    )


@dataclass
class FakeFred:
    responses: dict[str, object] = field(default_factory=dict)
    calls: list[str] = field(default_factory=list)

    def observations(self, series_id, start, end, vintage=None):
        self.calls.append(series_id)
        return self.responses[series_id]


@dataclass
class FakeYf:
    response: object = None
    calls: list[str] = field(default_factory=list)

    def daily(self, instrument, start, end):
        self.calls.append(instrument)
        return self.response


def _source(fred: FakeFred, yf: FakeYf) -> FxDailySource:
    return FxDailySource(fred=fred, fallback=yf)  # type: ignore[arg-type]


def test_protocol_is_satisfied() -> None:
    src = _source(FakeFred(), FakeYf())
    assert isinstance(src, FxRateSource)


def test_cad_is_inverted_from_units_per_usd() -> None:
    fred = FakeFred(
        responses={
            "DEXCAUS": Ok(
                (
                    _obs("fred", "DEXCAUS", date(2026, 11, 20), "1.25"),
                    _obs("fred", "DEXCAUS", date(2026, 11, 23), "2"),
                )
            )
        }
    )
    out = unwrap(_source(fred, FakeYf()).daily("CAD", "USD", START, END))
    assert [o.series for o in out] == ["CADUSD", "CADUSD"]
    assert out[0].value == Decimal(1) / Decimal("1.25")
    assert out[1].value == Decimal("0.5")
    assert all(o.source == "fred" for o in out)


def test_eur_is_used_directly_and_missing_stays_missing() -> None:
    fred = FakeFred(
        responses={
            "DEXUSEU": Ok(
                (
                    _obs("fred", "DEXUSEU", date(2026, 11, 20), "1.0894"),
                    _obs("fred", "DEXUSEU", date(2026, 11, 21), None),
                )
            )
        }
    )
    out = unwrap(_source(fred, FakeYf()).daily("EUR", "USD", START, END))
    assert out[0].value == Decimal("1.0894")
    assert out[1].value is None
    assert "missing" in out[1].flags
    assert out[1].source == "fred"


def test_fred_failure_falls_back_to_yfinance() -> None:
    fred = FakeFred(
        responses={
            "DEXUSEU": Err(ProviderError("fred", ErrorKind.UNAVAILABLE, "timeout"))
        }
    )
    yf_obs = _obs("yfinance", "EURUSD=X", date(2026, 11, 20), "1.09")
    yf = FakeYf(response=Ok((yf_obs,)))
    out = unwrap(_source(fred, yf).daily("EUR", "USD", START, END))
    assert yf.calls == [yf_symbol("EUR")] == ["EURUSD=X"]
    assert out[0].source == "yfinance"
    assert out[0].series == "EURUSD"
    assert out[0].value == Decimal("1.09")


def test_both_failing_returns_err_not_raise() -> None:
    fred = FakeFred(
        responses={"DEXCAUS": Err(ProviderError("fred", ErrorKind.UNAVAILABLE, "down"))}
    )
    yf = FakeYf(
        response=Err(ProviderError("yfinance", ErrorKind.NOT_FOUND, "no history"))
    )
    result = _source(fred, yf).daily("CAD", "USD", START, END)
    assert is_err(result)
    assert unwrap_err(result).kind is ErrorKind.NOT_FOUND


def test_unsupported_quote_and_unknown_base_are_errors() -> None:
    src = _source(FakeFred(), FakeYf())
    assert unwrap_err(src.daily("EUR", "GBP", START, END)).kind is ErrorKind.NOT_FOUND
    assert unwrap_err(src.daily("XYZ", "USD", START, END)).kind is ErrorKind.NOT_FOUND
    assert unwrap_err(src.daily("USD", "USD", START, END)).kind is ErrorKind.BAD_DATA
    assert unwrap_err(src.daily("CAD", "USD", END, START)).kind is ErrorKind.BAD_DATA
