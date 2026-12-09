"""yfinance adapter tests. No network: a fake backend serves fixtures in its shapes.

The single ``live`` test runs only when ``PLATFORM_LIVE_TESTS=1`` is set.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
from platform_data.adapters.yf import (
    RATE_LIMIT,
    TERMS_CHECKED,
    TERMS_URLS,
    YFinanceSource,
)
from platform_data.provider import ErrorKind, ProviderError
from platform_data.ratelimit import RateLimiter
from platform_data.records import DividendRecord
from platform_data.result import Err, Ok, is_err, unwrap, unwrap_err

FIXTURES = Path(__file__).parent / "fixtures" / "yfinance"
NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
START, END = date(2026, 11, 30), date(2026, 12, 2)
#: Expiry of the captured chain fixture (the first listed expiry at capture time).
CHAIN_EXPIRY = date(2026, 12, 7)


def _load(name: str):
    return json.loads((FIXTURES / name).read_text())


def _frame(spec: dict) -> pd.DataFrame:
    frame = pd.DataFrame(spec["data"], columns=spec["columns"])
    if spec["index"] and isinstance(spec["index"][0], str):
        frame.index = pd.to_datetime(spec["index"], utc=True).tz_convert(
            "America/New_York"
        )
    return frame


def _chain_obj(spec: dict):
    def side(part: dict) -> pd.DataFrame:
        frame = pd.DataFrame(part["data"], columns=part["columns"])
        frame["lastTradeDate"] = pd.to_datetime(frame["lastTradeDate"], utc=True)
        return frame

    return SimpleNamespace(calls=side(spec["calls"]), puts=side(spec["puts"]))


class FakeBackend:
    """Serves one canned answer per call, or raises a given exception."""

    def __init__(
        self, *, history=None, info=None, expiries=None, chain=None, raises=None
    ):
        self.history_frame = history
        self.info_dict = info
        self.expiry_list = expiries
        self.chain_obj = chain
        self.raises = raises
        self.dividend_series = None
        self.calls: list[tuple] = []

    def _maybe_raise(self):
        if self.raises is not None:
            raise self.raises

    def history(self, symbol, start, end):
        self.calls.append(("history", symbol, start, end))
        self._maybe_raise()
        return self.history_frame

    def info(self, symbol):
        self.calls.append(("info", symbol))
        self._maybe_raise()
        return self.info_dict

    def expiries(self, symbol):
        self.calls.append(("expiries", symbol))
        self._maybe_raise()
        return self.expiry_list

    def option_chain(self, symbol, expiry):
        self.calls.append(("option_chain", symbol, expiry))
        self._maybe_raise()
        return self.chain_obj

    def dividends(self, symbol):
        self.calls.append(("dividends", symbol))
        self._maybe_raise()
        return self.dividend_series


def _source(backend: FakeBackend) -> YFinanceSource:
    return YFinanceSource(
        backend=backend,
        limiter=RateLimiter(RATE_LIMIT, sleep=lambda _s: None),
        clock=lambda: NOW,
        sleep=lambda _s: None,
    )


def _ok_backend(**overrides) -> FakeBackend:
    base = dict(
        history=_frame(_load("history_ok.json")),
        info=_load("quote_ok.json"),
        expiries=_load("expiries_ok.json"),
        chain=_chain_obj(_load("chain_ok.json")),
    )
    base.update(overrides)
    return FakeBackend(**base)


# ------------------------------------------------------------ metadata


def test_terms_are_recorded() -> None:
    assert TERMS_CHECKED == date(2026, 12, 6)
    assert TERMS_URLS and all(u.startswith("https://") for u in TERMS_URLS)
    assert RATE_LIMIT.per_second == 1.0


# --------------------------------------------------------------- daily


def test_daily_success_has_provenance_and_flags() -> None:
    backend = _ok_backend()
    values = unwrap(_source(backend).daily("AAPL", START, END))
    assert len(values) == 20  # captured history fixture
    assert values[-1].as_of == date(2026, 12, 4)
    assert values[-1].value == Decimal("345.8699951171875")
    assert all(o.value is not None for o in values)
    for obs in values:
        assert obs.source == "yfinance" and obs.series == "AAPL"
        assert obs.retrieved_at == NOW
        assert {"unofficial", "delayed"} <= obs.flags
    # end is exclusive in yfinance, so the adapter asks for end + 1 day.
    assert backend.calls == [("history", "AAPL", START, date(2026, 12, 3))]


def test_daily_unknown_symbol_is_not_found() -> None:
    backend = _ok_backend(history=_frame(_load("history_empty.json")))
    error = unwrap_err(_source(backend).daily("NOPE", START, END))
    assert error.kind is ErrorKind.NOT_FOUND


def test_daily_bad_close_is_bad_data() -> None:
    backend = _ok_backend(history=_frame(_load("history_bad_close.json")))
    assert (
        unwrap_err(_source(backend).daily("AAPL", START, END)).kind
        is ErrorKind.BAD_DATA
    )


def test_daily_rate_limited_returns_err() -> None:
    class RateLimitError(Exception):
        pass

    RateLimitError.__name__ = "YFRateLimitError"
    backend = _ok_backend(raises=RateLimitError("slow down"))
    assert (
        unwrap_err(_source(backend).daily("AAPL", START, END)).kind
        is ErrorKind.RATE_LIMITED
    )


def test_daily_network_failure_returns_unavailable() -> None:
    backend = _ok_backend(raises=ConnectionError("reset"))
    assert (
        unwrap_err(_source(backend).daily("AAPL", START, END)).kind
        is ErrorKind.UNAVAILABLE
    )


def test_daily_second_call_is_served_from_cache() -> None:
    backend = _ok_backend()
    source = _source(backend)
    source.daily("AAPL", START, END)
    source.daily("AAPL", START, END)
    assert len([c for c in backend.calls if c[0] == "history"]) == 1


def test_daily_rejects_inverted_range_without_calling_backend() -> None:
    backend = _ok_backend()
    result = _source(backend).daily("AAPL", END, START)
    assert is_err(result) and backend.calls == []


# --------------------------------------------------------------- quote


def test_quote_success_uses_trade_date_as_as_of() -> None:
    obs = unwrap(_source(_ok_backend()).quote("AAPL"))[0]
    assert obs.value == Decimal("345.87")
    assert obs.as_of == datetime.fromtimestamp(1796418001, tz=UTC).date()
    assert {"unofficial", "delayed"} <= obs.flags


def test_quote_without_price_is_missing_not_fabricated() -> None:
    backend = _ok_backend(info=_load("quote_no_price.json"))
    obs = unwrap(_source(backend).quote("AAPL"))[0]
    assert obs.value is None and "missing" in obs.flags


def test_quote_empty_info_is_not_found() -> None:
    backend = _ok_backend(info=_load("quote_empty.json"))
    assert unwrap_err(_source(backend).quote("NOPE")).kind is ErrorKind.NOT_FOUND


# ------------------------------------------------------------- expiries


def test_expiries_parse_to_dates() -> None:
    assert unwrap(_source(_ok_backend()).expiries("AAPL")) == [
        date(2026, 12, 7),
        date(2026, 12, 9),
        date(2026, 12, 11),
        date(2026, 12, 14),
        date(2026, 12, 16),
    ]


def test_expiries_bad_date_is_bad_data() -> None:
    backend = _ok_backend(expiries=_load("expiries_bad_date.json"))
    assert unwrap_err(_source(backend).expiries("AAPL")).kind is ErrorKind.BAD_DATA


def test_expiries_empty_is_not_found() -> None:
    backend = _ok_backend(expiries=[])
    assert unwrap_err(_source(backend).expiries("NOPE")).kind is ErrorKind.NOT_FOUND


# ---------------------------------------------------------------- chain


def test_chain_contracts_are_full_option_quotes() -> None:
    quotes = unwrap(_source(_ok_backend()).chain("AAPL", CHAIN_EXPIRY))
    assert len(quotes) == 10  # captured chain, trimmed to 6 calls and 4 puts
    by_symbol = {q.occ_symbol: q for q in quotes}
    call = by_symbol["AAPL261207C00270000"]
    assert call.underlying == "AAPL"
    assert call.expiry == CHAIN_EXPIRY
    assert call.right == "C" and call.strike == Decimal("270.0")
    assert call.bid == Decimal("75.05") and call.ask == Decimal("77.1")
    assert call.last == Decimal("75.29")
    assert call.volume == 56 and call.open_interest == 3
    assert call.implied_vol is not None
    assert call.last_trade_time == datetime(2026, 12, 4, 20, 53, 9, tzinfo=UTC)
    assert call.as_of == date(2026, 12, 4)
    assert {"unofficial", "delayed"} <= call.flags
    assert call.source == "yfinance" and call.retrieved_at == NOW
    put = by_symbol["AAPL261207P00270000"]
    assert put.right == "P"
    assert put.bid == Decimal("0.0")  # reported as 0 by the source, kept as 0
    assert "missing" not in put.flags


def test_chain_untraded_contract_has_no_trade_time_or_last() -> None:
    spec = _load("chain_ok.json")
    row = spec["calls"]["data"][0]
    row[1] = None  # lastTradeDate
    row[3] = None  # lastPrice
    quote = unwrap(
        _source(_ok_backend(chain=_chain_obj(spec))).chain("AAPL", CHAIN_EXPIRY)
    )[0]
    assert quote.last_trade_time is None and quote.last is None
    assert quote.as_of == NOW.date()
    assert "no_trades" in quote.flags


def test_chain_missing_bid_or_ask_is_none_not_zero() -> None:
    spec = _load("chain_ok.json")
    spec["calls"]["data"][0][4] = None  # bid
    spec["calls"]["data"][0][5] = None  # ask
    backend = _ok_backend(chain=_chain_obj(spec))
    quote = unwrap(_source(backend).chain("AAPL", CHAIN_EXPIRY))[0]
    assert quote.bid is None and quote.ask is None
    assert "missing" in quote.flags


def test_chain_rejects_contract_for_another_expiry() -> None:
    backend = _ok_backend()
    result = _source(backend).chain("AAPL", date(2027, 1, 15))
    assert unwrap_err(result).kind is ErrorKind.BAD_DATA


def test_parse_occ_extracts_expiry_and_right() -> None:
    from platform_data.adapters.yf import _parse_occ

    assert _parse_occ("AAPL261218C00250000") == (date(2026, 12, 18), "C")
    assert _parse_occ("AAPL261218P00250000") == (date(2026, 12, 18), "P")
    with pytest.raises(ProviderError):
        _parse_occ("AAPL-bad")


def test_chain_passes_expiry_as_iso_string() -> None:
    backend = _ok_backend()
    _source(backend).chain("AAPL", CHAIN_EXPIRY)
    assert backend.calls == [("option_chain", "AAPL", "2026-12-07")]


def test_chain_empty_is_not_found() -> None:
    empty = SimpleNamespace(calls=pd.DataFrame(), puts=pd.DataFrame())
    backend = _ok_backend(chain=empty)
    assert (
        unwrap_err(_source(backend).chain("AAPL", CHAIN_EXPIRY)).kind
        is ErrorKind.NOT_FOUND
    )


# ------------------------------------------------- never raises (D30)


@pytest.mark.parametrize(
    "call",
    [
        lambda s: s.daily("", START, END),
        lambda s: s.quote(""),
        lambda s: s.expiries(""),
        lambda s: s.chain("", CHAIN_EXPIRY),
    ],
)
def test_empty_arguments_return_err(call) -> None:
    result = call(_source(_ok_backend()))
    assert isinstance(result, Err)
    assert isinstance(unwrap_err(result), ProviderError)


def test_unexpected_backend_exception_becomes_err() -> None:
    backend = _ok_backend(raises=RuntimeError("boom"))
    for result in (
        _source(backend).quote("AAPL"),
        _source(backend).expiries("AAPL"),
        _source(backend).chain("AAPL", CHAIN_EXPIRY),
    ):
        assert isinstance(result, Err)
        assert unwrap_err(result).kind is ErrorKind.BAD_DATA


def test_success_is_ok() -> None:
    assert isinstance(_source(_ok_backend()).quote("AAPL"), Ok)


# ---------------------------------------------------------------- live


@pytest.mark.live
def test_live_quote_and_chain() -> None:
    source = YFinanceSource()
    quote = source.quote("AAPL")
    assert isinstance(quote, Ok)
    expiries = unwrap(source.expiries("AAPL"))
    assert expiries
    assert isinstance(source.chain("AAPL", expiries[0]), Ok)


# ------------------------------------------------------------- dividends


def _dividend_series(rows: list[tuple[str, object]]) -> pd.Series:
    index = pd.DatetimeIndex([pd.Timestamp(d, tz="America/New_York") for d, _ in rows])
    return pd.Series([v for _, v in rows], index=index, dtype=object)


def test_dividends_are_records_with_ex_date_and_decimal_amount() -> None:
    backend = _ok_backend()
    backend.dividend_series = _dividend_series(
        [("2026-08-11", 0.26), ("2026-05-12", 0.25), ("2026-02-10", 0.25)]
    )
    records = unwrap(_source(backend).dividends("AAPL", date(2026, 1, 1), END))
    assert [r.ex_date for r in records] == [
        date(2026, 2, 10),
        date(2026, 5, 12),
        date(2026, 8, 11),
    ]
    assert records[-1].amount == Decimal("0.26")
    assert all(isinstance(r.amount, Decimal) for r in records)
    assert all(isinstance(r, DividendRecord) for r in records)
    assert all(r.source == "yfinance" and r.as_of == r.ex_date for r in records)
    assert all({"unofficial", "delayed"} <= r.flags for r in records)
    assert records[0].retrieved_at == NOW


def test_dividends_filter_to_requested_range() -> None:
    backend = _ok_backend()
    backend.dividend_series = _dividend_series(
        [("2026-02-10", 0.25), ("2026-05-12", 0.25), ("2026-08-11", 0.26)]
    )
    records = unwrap(
        _source(backend).dividends("AAPL", date(2026, 5, 1), date(2026, 6, 1))
    )
    assert [r.ex_date for r in records] == [date(2026, 5, 12)]


def test_dividends_no_history_is_empty_ok() -> None:
    backend = _ok_backend()
    backend.dividend_series = _dividend_series([])
    assert unwrap(_source(backend).dividends("ZZZ", START, END)) == []


def test_dividends_missing_amount_is_none_not_zero() -> None:
    backend = _ok_backend()
    backend.dividend_series = _dividend_series([("2026-02-10", float("nan"))])
    (record,) = unwrap(_source(backend).dividends("AAPL", date(2026, 1, 1), END))
    assert record.amount is None
    assert "missing" in record.flags


def test_dividends_negative_amount_is_bad_data() -> None:
    backend = _ok_backend()
    backend.dividend_series = _dividend_series([("2026-02-10", -0.5)])
    result = _source(backend).dividends("AAPL", date(2026, 1, 1), END)
    assert isinstance(result, Err)
    assert unwrap_err(result).kind is ErrorKind.BAD_DATA


def test_dividends_rate_limit_and_failures_return_err() -> None:
    limited = _ok_backend(raises=RuntimeError("429 Too Many Requests"))
    result = _source(limited).dividends("AAPL", START, END)
    assert unwrap_err(result).kind is ErrorKind.RATE_LIMITED
    down = _ok_backend(raises=ConnectionError("down"))
    assert unwrap_err(_source(down).dividends("AAPL", START, END)).kind is (
        ErrorKind.UNAVAILABLE
    )


def test_dividends_cached_per_symbol() -> None:
    backend = _ok_backend()
    backend.dividend_series = _dividend_series([("2026-02-10", 0.25)])
    source = _source(backend)
    source.dividends("AAPL", date(2026, 1, 1), END)
    source.dividends("AAPL", date(2025, 1, 1), date(2026, 1, 1))
    assert [c for c in backend.calls if c[0] == "dividends"] == [("dividends", "AAPL")]


def test_dividends_reject_empty_instrument_and_inverted_range() -> None:
    source = _source(_ok_backend())
    assert isinstance(source.dividends("", START, END), Err)
    assert isinstance(source.dividends("AAPL", END, START), Err)


def test_daily_ohlcv_keeps_open_high_low_volume() -> None:
    backend = _ok_backend()
    bars = unwrap(_source(backend).daily_ohlcv("AAPL", START, END))
    assert len(bars) == 20
    last = bars[-1]
    assert last["as_of"] == date(2026, 12, 4)
    for key in ("open", "high", "low", "volume"):
        assert last[key] is not None, key


def test_daily_ohlcv_unknown_symbol_is_not_found() -> None:
    backend = _ok_backend(history=_frame(_load("history_empty.json")))
    error = unwrap_err(_source(backend).daily_ohlcv("NOPE", START, END))
    assert error.kind is ErrorKind.NOT_FOUND
