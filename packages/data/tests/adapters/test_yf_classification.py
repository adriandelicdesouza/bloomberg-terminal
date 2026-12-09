"""yfinance sector and industry: blank is None, unknown symbol is NOT_FOUND."""

from __future__ import annotations

from datetime import UTC, datetime

from platform_data.adapters.yf import YFinanceSource
from platform_data.provider import ErrorKind, ProviderError
from platform_data.result import Err, Ok

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


class _Backend:
    def __init__(self, info=None, raises=None):
        self._info = info
        self._raises = raises

    def info(self, symbol):
        if self._raises:
            raise self._raises
        return self._info

    def history(self, *a, **k):  # pragma: no cover - unused here
        raise NotImplementedError

    def expiries(self, *a, **k):  # pragma: no cover
        raise NotImplementedError

    def option_chain(self, *a, **k):  # pragma: no cover
        raise NotImplementedError

    def dividends(self, *a, **k):  # pragma: no cover
        raise NotImplementedError


def _source(info=None, raises=None) -> YFinanceSource:
    return YFinanceSource(
        backend=_Backend(info=info, raises=raises),
        sleep=lambda _s: None,
        clock=lambda: NOW,
    )


def test_sector_and_industry_are_returned_with_source_and_time():
    result = _source(
        {"sector": "Technology", "industry": "Consumer Electronics"}
    ).classification("AAPL")
    assert isinstance(result, Ok)
    c = result.value
    assert (c.symbol, c.sector, c.industry, c.source, c.retrieved_at) == (
        "AAPL",
        "Technology",
        "Consumer Electronics",
        "yfinance",
        NOW,
    )


def test_blank_or_missing_fields_stay_none_never_guessed():
    result = _source({"sector": "  ", "longName": "ETF"}).classification("SPY")
    assert isinstance(result, Ok)
    assert result.value.sector is None
    assert result.value.industry is None


def test_empty_profile_is_not_found_not_an_empty_success():
    result = _source({}).classification("NOPE")
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.NOT_FOUND


def test_rate_limit_from_the_library_maps_to_a_provider_error():
    result = _source(
        raises=ProviderError("yfinance", ErrorKind.RATE_LIMITED, "slow down")
    ).classification("AAPL")
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.RATE_LIMITED


def test_empty_symbol_is_bad_data():
    result = _source({"sector": "Tech"}).classification("")
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.BAD_DATA
