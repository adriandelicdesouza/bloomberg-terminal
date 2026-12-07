"""Every adapter satisfies the domain Protocol it implements (D30). No network.

Domain methods return ``Result[Sequence[T], ProviderError]``. The second test checks
that a failing source comes back as ``Err`` and is never raised.
"""

from __future__ import annotations

from datetime import date

import httpx
import pytest
from platform_data.adapters import ken_french, nyfed
from platform_data.adapters.atl_mpt import AtlMptProvider
from platform_data.adapters.boc_valet import BocValetProvider
from platform_data.adapters.cftc import CftcCotAdapter
from platform_data.adapters.damodaran import DamodaranSource
from platform_data.adapters.fred import FredProvider, FredVolIndexSource
from platform_data.adapters.kalshi import KalshiSource
from platform_data.adapters.ken_french import KenFrenchProvider
from platform_data.adapters.news import GdeltNewsSource, RssNewsSource
from platform_data.adapters.nyfed import NyFedAdapter
from platform_data.adapters.openfigi import OpenFigiSource
from platform_data.adapters.polymarket import PolymarketSource
from platform_data.adapters.sec import SecProvider
from platform_data.adapters.sec_13f import Form13FSource
from platform_data.adapters.sec_form4 import Form4Source
from platform_data.adapters.treasury import TreasuryCurveProvider, TreasuryCurveSource
from platform_data.adapters.yf import YFinanceSource
from platform_data.interfaces import (
    ChainSource,
    CurveSource,
    FactorSource,
    FilingsSource,
    IdentifierSource,
    InsiderTxSource,
    NewsSource,
    PositioningSource,
    PredictionSource,
    PriceSource,
    RateProbSource,
    ReferenceDataSource,
    SeriesSource,
    VolIndexSource,
)
from platform_data.provider import Provider, ProviderError, RateLimit
from platform_data.ratelimit import RateLimiter
from platform_data.result import is_err, unwrap_err
from platform_data.retry import RetryPolicy

DAY = date(2026, 11, 3)
SEC_UA = "Platform Research ops@platform-research.dev"  # test value, not a real contact


def _no_sleep(_seconds: float) -> None:
    return None


def _limiter() -> RateLimiter:
    return RateLimiter(RateLimit(per_second=1000), sleep=_no_sleep)


def _status(code: int) -> httpx.MockTransport:
    return httpx.MockTransport(lambda request: httpx.Response(code, content=b"{}"))


def _fred() -> FredProvider:
    return FredProvider(transport=_status(404), limiter=_limiter())


def _cftc() -> CftcCotAdapter:
    return CftcCotAdapter(_status(404), limiter=_limiter())


def _ken_french() -> KenFrenchProvider:
    client = httpx.Client(base_url=ken_french.BASE_URL, transport=_status(404))
    return KenFrenchProvider(client=client)


def _kalshi() -> KalshiSource:
    return KalshiSource(
        transport=_status(404),
        retry=RetryPolicy(attempts=1, base_delay=0.0, max_delay=0.0),
        sleep=_no_sleep,
    )


def _polymarket() -> PolymarketSource:
    return PolymarketSource(
        transport=_status(404),
        retry=RetryPolicy(attempts=1, base_delay=0.0, max_delay=0.0),
        limiter=_limiter(),
        sleep=_no_sleep,
    )


def _nyfed() -> NyFedAdapter:
    client = httpx.Client(transport=_status(404), base_url=nyfed.BASE_URL)
    return NyFedAdapter(
        client,
        limiter=_limiter(),
        retry=RetryPolicy(attempts=1, base_delay=0.0, max_delay=0.0),
        sleep=_no_sleep,
    )


def _boc() -> BocValetProvider:
    return BocValetProvider(transport=_status(404), sleep=_no_sleep)


def _openfigi() -> OpenFigiSource:
    return OpenFigiSource(
        transport=_status(404),
        sleep=_no_sleep,
        retry_policy=RetryPolicy(attempts=1, base_delay=0.0, max_delay=0.0),
    )


def _damodaran() -> DamodaranSource:
    return DamodaranSource(
        httpx.Client(transport=_status(404)),
        limiter=_limiter(),
        sleep=_no_sleep,
    )


def _sec() -> SecProvider:
    return SecProvider(user_agent=SEC_UA, transport=_status(404), limiter=_limiter())


def _form13f() -> Form13FSource:
    return Form13FSource(
        _sec(),
        dataset_url="https://www.sec.gov/x/sample.zip",
        instrument_cusips={"MSFT": "594918104"},
    )


def _treasury() -> TreasuryCurveSource:
    provider = TreasuryCurveProvider(transport=_status(404), sleep=_no_sleep)
    return TreasuryCurveSource(provider)


def _yfinance() -> YFinanceSource:
    class _Down:
        def _fail(self, *_args):
            raise ConnectionError("offline")

        history = info = expiries = option_chain = _fail

    return YFinanceSource(
        backend=_Down(),
        limiter=RateLimiter(RateLimit(per_second=1000), sleep=_no_sleep),
    )


def _gdelt() -> GdeltNewsSource:
    return GdeltNewsSource(
        httpx.Client(transport=_status(404)),
        retry=RetryPolicy(attempts=1, base_delay=0.0, max_delay=0.0),
        sleep=_no_sleep,
    )


def _rss() -> RssNewsSource:
    return RssNewsSource(
        httpx.Client(transport=_status(404)),
        retry=RetryPolicy(attempts=1, base_delay=0.0, max_delay=0.0),
        sleep=_no_sleep,
    )


CASES = [
    pytest.param(_fred, (SeriesSource,), id="fred"),
    pytest.param(
        lambda: FredVolIndexSource(_fred()), (VolIndexSource,), id="fred_vol_index"
    ),
    pytest.param(_cftc, (PositioningSource,), id="cftc"),
    pytest.param(_ken_french, (FactorSource,), id="ken_french"),
    pytest.param(_kalshi, (PredictionSource, RateProbSource), id="kalshi"),
    pytest.param(_nyfed, (SeriesSource, RateProbSource), id="nyfed"),
    pytest.param(_polymarket, (PredictionSource, RateProbSource), id="polymarket"),
    pytest.param(_boc, (SeriesSource,), id="boc_valet"),
    pytest.param(_openfigi, (IdentifierSource,), id="openfigi"),
    pytest.param(_damodaran, (ReferenceDataSource,), id="damodaran"),
    pytest.param(_sec, (FilingsSource,), id="sec"),
    pytest.param(lambda: Form4Source(_sec()), (InsiderTxSource,), id="sec_form4"),
    pytest.param(_form13f, (), id="sec_13f"),
    pytest.param(_treasury, (CurveSource,), id="treasury_curve"),
    pytest.param(_yfinance, (PriceSource, ChainSource), id="yfinance"),
    pytest.param(_gdelt, (NewsSource,), id="gdelt_news"),
    pytest.param(_rss, (NewsSource,), id="rss_news"),
    pytest.param(
        lambda: TreasuryCurveProvider(transport=_status(404), sleep=_no_sleep),
        (),
        id="treasury_provider",
    ),
    pytest.param(lambda: AtlMptProvider(transport=_status(404)), (), id="atl_mpt"),
]


@pytest.mark.parametrize(("make", "protocols"), CASES)
def test_adapter_satisfies_its_protocols(make, protocols) -> None:
    adapter = make()
    # Form4Source and TreasuryCurveSource wrap a provider; they have no fetch method.
    if hasattr(adapter, "fetch"):
        assert isinstance(adapter, Provider)
    for protocol in protocols:
        assert isinstance(adapter, protocol), protocol.__name__


DOMAIN_CALLS = [
    pytest.param(_fred, "meta", ("EFFR",), id="fred.meta"),
    pytest.param(
        _fred,
        "observations",
        ("DGS10", DAY, DAY),
        id="fred.observations",
    ),
    pytest.param(
        lambda: FredVolIndexSource(_fred()), "daily", ("VIX",), id="fred_vol.daily"
    ),
    pytest.param(
        lambda: FredVolIndexSource(_fred()),
        "daily",
        ("VIX9D",),
        id="fred_vol.daily_not_on_fred",
    ),
    pytest.param(_cftc, "cot", ("13874A",), id="cftc.cot"),
    pytest.param(_ken_french, "factors", ("ff3", "monthly"), id="ken_french.factors"),
    pytest.param(_kalshi, "markets", ("KXFED",), id="kalshi.markets"),
    pytest.param(_kalshi, "prices", (["A-1"],), id="kalshi.prices"),
    pytest.param(_kalshi, "fomc", ("KXFED-26DEC",), id="kalshi.fomc"),
    pytest.param(_polymarket, "markets", ("fed",), id="polymarket.markets"),
    pytest.param(_polymarket, "prices", (["111"],), id="polymarket.prices"),
    pytest.param(_polymarket, "fomc", ("December",), id="polymarket.fomc"),
    pytest.param(_nyfed, "meta", ("EFFR",), id="nyfed.meta"),
    pytest.param(_nyfed, "fomc", ("2026-12-16",), id="nyfed.fomc"),
    pytest.param(_boc, "meta", ("V39079",), id="boc.meta"),
    pytest.param(_openfigi, "map", (["IBM"],), id="openfigi.map"),
    pytest.param(_damodaran, "erp", (), id="damodaran.erp"),
    pytest.param(_damodaran, "industry_betas", (), id="damodaran.industry_betas"),
    pytest.param(_sec, "submissions", ("320193",), id="sec.submissions"),
    pytest.param(
        lambda: Form4Source(_sec()), "insider_tx", ("320193",), id="form4.insider_tx"
    ),
    pytest.param(_form13f, "holdings_13f", ("MSFT",), id="sec_13f.holdings_13f"),
    pytest.param(_treasury, "curve", ("UST_PAR", DAY), id="treasury.curve"),
    pytest.param(_yfinance, "daily", ("AAPL", DAY, DAY), id="yfinance.daily"),
    pytest.param(_yfinance, "quote", ("AAPL",), id="yfinance.quote"),
    pytest.param(_yfinance, "expiries", ("AAPL",), id="yfinance.expiries"),
    pytest.param(_yfinance, "chain", ("AAPL", DAY), id="yfinance.chain"),
    pytest.param(_gdelt, "headlines", ("fed", DAY), id="gdelt.headlines"),
    pytest.param(_rss, "headlines", ("fed", DAY), id="rss.headlines"),
]


@pytest.mark.parametrize(("make", "method", "args"), DOMAIN_CALLS)
def test_failing_source_returns_err_and_never_raises(make, method, args) -> None:
    adapter = make()
    result = getattr(adapter, method)(*args)
    assert is_err(result)
    assert isinstance(unwrap_err(result), ProviderError)
