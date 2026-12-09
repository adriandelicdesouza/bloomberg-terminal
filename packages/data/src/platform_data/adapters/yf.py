"""yfinance adapter: daily prices, quotes and option chains (#74, spec 05, D7/D32).

Implements :class:`~platform_data.interfaces.PriceSource` (``daily``, ``quote``) and
:class:`~platform_data.interfaces.ChainSource` (``expiries``, ``chain``). Every domain
method returns ``Result[Sequence[T], ProviderError]`` (D30) and never raises.

Terms (D32, decided on #74): Yahoo's Terms of Service section 2(d)(ix) forbid accessing
or collecting data "using any automated means ... for any purpose without our express,
prior permission", and section 2(d)(x) bars building a database or archive from it.
This adapter is automated collection that those clauses cover. The owner accepted that
risk for personal, low-volume use (D32). Terms checked 2026-12-06 at
``https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html``. The library is unofficial
and may break. Not for redistribution.

Controls:

* Every call to the library goes through a :class:`~platform_data.ratelimit.RateLimiter`
  (``RATE_LIMIT``, one request per second).
* Results are cached in memory for a short TTL per kind (``TTL``). Nothing is persisted.
* Every value carries ``unofficial`` and ``delayed`` in its flags. Values are as the
  library returns them, with ``source`` = ``yfinance`` and the retrieval time.
* Rate-limit and network failures come back as ``Err`` with the matching
  :class:`~platform_data.provider.ErrorKind`. The adapter does not retry in a loop.
* An empty answer for an unknown symbol is ``NOT_FOUND``, not an empty success.

Chain records: each listed contract is one :class:`~platform_data.records.OptionQuote`
with bid, ask, last, volume, open interest, Yahoo's implied volatility (not
authoritative) and ``last_trade_time``. Missing bid or ask is ``None``, never zero.

The yfinance library is reached only through :class:`YFBackend`. The default backend
wraps ``yfinance.Ticker``. Tests inject a fake backend, so the test suite makes no
network calls.
"""

from __future__ import annotations

import os
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Literal, Protocol

from platform_data.provider import (
    ErrorKind,
    Observation,
    ProviderError,
    RateLimit,
)
from platform_data.ratelimit import RateLimiter
from platform_data.records import DividendRecord, OptionQuote
from platform_data.result import Err, Ok, Result

TERMS_CHECKED = date(2026, 12, 6)
TERMS_URLS: tuple[str, ...] = (
    "https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html",
)
PROVIDER_ID = "yfinance"
RATE_LIMIT = RateLimit(per_second=1.0)
#: Cache lifetime in seconds, per kind of answer.
TTL: Mapping[str, float] = {
    "daily": 3600.0,
    "quote": 60.0,
    "expiries": 86400.0,
    "chain": 900.0,
    "dividends": 3600.0,
}
FLAG_UNOFFICIAL = "unofficial"
FLAG_DELAYED = "delayed"
FLAG_MISSING = "missing"
FLAG_NO_TRADES = "no_trades"


class YFBackend(Protocol):
    """The three library calls the adapter needs. Tests replace this with a fake."""

    def history(self, symbol: str, start: date, end: date) -> Any:
        """Daily OHLCV frame, ``end`` exclusive. Columns include ``Close``."""
        ...

    def info(self, symbol: str) -> Mapping[str, Any]:
        """Quote fields, including ``regularMarketPrice`` and ``regularMarketTime``."""
        ...

    def expiries(self, symbol: str) -> Sequence[str]:
        """Option expiry dates as ``YYYY-MM-DD`` strings."""
        ...

    def option_chain(self, symbol: str, expiry: str) -> Any:
        """Object with ``calls`` and ``puts`` frames (``contractSymbol``,
        ``lastPrice``, ``lastTradeDate``)."""
        ...

    def dividends(self, symbol: str) -> Any:
        """Cash dividend series: index is the ex-dividend date (tz-aware), value the
        per-share amount. Empty when the company has paid none."""
        ...


class YFinanceBackend:
    """Default backend: the ``yfinance`` library. Imported lazily."""

    def __init__(self) -> None:
        import tempfile

        import yfinance

        # yfinance keeps its cookie and timezone caches under the home directory.
        # The worker's home is read-only, so use a writable temp directory.
        yfinance.set_tz_cache_location(
            os.environ.get("YFINANCE_CACHE_DIR")
            or os.path.join(tempfile.gettempdir(), "py-yfinance")
        )
        self._yf = yfinance

    def history(self, symbol: str, start: date, end: date) -> Any:
        ticker = self._yf.Ticker(symbol)
        return ticker.history(
            start=start.isoformat(),
            end=end.isoformat(),
            interval="1d",
            auto_adjust=False,
            raise_errors=True,
        )

    def info(self, symbol: str) -> Mapping[str, Any]:
        return self._yf.Ticker(symbol).info

    def expiries(self, symbol: str) -> Sequence[str]:
        return tuple(self._yf.Ticker(symbol).options)

    def option_chain(self, symbol: str, expiry: str) -> Any:
        return self._yf.Ticker(symbol).option_chain(expiry)

    def dividends(self, symbol: str) -> Any:
        return self._yf.Ticker(symbol).dividends


@dataclass(frozen=True)
class Classification:
    """Sector and industry as Yahoo reports them (None when blank). Never guessed."""

    symbol: str
    sector: str | None
    industry: str | None
    source: str
    retrieved_at: datetime


def _optional_text(raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    return text or None


class YFinanceSource:
    """yfinance prices, quotes and option chains. Implements ``PriceSource`` and
    ``ChainSource``."""

    id = PROVIDER_ID
    terms_checked = TERMS_CHECKED
    rate_limit = RATE_LIMIT

    def __init__(
        self,
        *,
        backend: YFBackend | None = None,
        limiter: RateLimiter | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._backend = backend if backend is not None else YFinanceBackend()
        self._limiter = limiter or RateLimiter(RATE_LIMIT, sleep=sleep)
        self._clock = clock
        self._monotonic = monotonic
        self._cache: dict[tuple[object, ...], tuple[float, Any]] = {}

    # ------------------------------------------------------- PriceSource

    def daily(
        self, instrument: str, start: date, end: date
    ) -> Result[Sequence[Observation], ProviderError]:
        """Daily closes for ``instrument`` from ``start`` to ``end``, inclusive."""
        return self._run(self._daily, instrument, start, end)

    def quote(self, instrument: str) -> Result[Sequence[Observation], ProviderError]:
        """Latest quote for ``instrument``, delayed."""
        return self._run(self._quote, instrument)

    # ------------------------------------------------------- ChainSource

    def expiries(self, underlying: str) -> Result[Sequence[date], ProviderError]:
        """Listed option expiry dates for ``underlying``."""
        return self._run(self._expiries, underlying)

    def chain(
        self, underlying: str, expiry: date
    ) -> Result[Sequence[OptionQuote], ProviderError]:
        """Option contracts (calls and puts) for ``underlying`` expiring ``expiry``."""
        return self._run(self._chain, underlying, expiry)

    # ----------------------------------------------------- DividendSource

    def dividends(
        self, instrument: str, start: date, end: date
    ) -> Result[Sequence[DividendRecord], ProviderError]:
        """Cash dividends for ``instrument`` with ex-dates from ``start`` to ``end``,
        inclusive. An empty success means no dividend in range (or none ever paid)."""
        return self._run(self._dividends, instrument, start, end)

    # --------------------------------------------------------- internals

    def classification(self, symbol: str) -> Result[Classification, ProviderError]:
        """Sector and industry for ``symbol``; blank when Yahoo has none."""
        return self._run(self._classification, symbol)

    def _classification(self, symbol: str) -> Classification:
        if not symbol:
            raise ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, "empty symbol")
        info = self._call(self._backend.info, symbol)
        if not info:
            raise ProviderError(
                PROVIDER_ID, ErrorKind.NOT_FOUND, f"no profile for {symbol}"
            )
        return Classification(
            symbol=symbol,
            sector=_optional_text(info.get("sector")),
            industry=_optional_text(info.get("industry")),
            source=PROVIDER_ID,
            retrieved_at=self._clock(),
        )

    def _run(self, fn: Callable[..., Any], *args: Any) -> Result[Any, ProviderError]:
        try:
            return Ok(fn(*args))
        except ProviderError as exc:
            return Err(exc)
        except Exception as exc:  # the public boundary never raises (D30)
            return Err(_classify(exc))

    def _cached(
        self, kind: str, key: tuple[object, ...], load: Callable[[], Any]
    ) -> Any:
        full_key = (kind, *key)
        now = self._monotonic()
        hit = self._cache.get(full_key)
        if hit is not None and hit[0] > now:
            return hit[1]
        value = load()
        self._cache[full_key] = (now + TTL[kind], value)
        return value

    def _call(self, fn: Callable[..., Any], *args: Any) -> Any:
        self._limiter.acquire()
        return fn(*args)

    def _daily(self, instrument: str, start: date, end: date) -> list[Observation]:
        if not instrument:
            raise ProviderError(
                PROVIDER_ID, ErrorKind.BAD_DATA, "instrument is required"
            )
        if end < start:
            raise ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, "end before start")

        def load() -> Any:
            # yfinance treats ``end`` as exclusive, so pass end + 1 day.
            return self._call(
                self._backend.history, instrument, start, end + timedelta(days=1)
            )

        frame = self._cached("daily", (instrument, start, end), load)
        if frame is None or len(frame) == 0:
            raise ProviderError(
                PROVIDER_ID, ErrorKind.NOT_FOUND, f"no history for {instrument}"
            )
        retrieved = self._clock()
        out: list[Observation] = []
        for ts, row in frame.iterrows():
            _require(row, ("Close",))
            out.append(
                Observation(
                    source=PROVIDER_ID,
                    series=instrument,
                    as_of=_as_date(ts),
                    value=_value(row["Close"]),
                    retrieved_at=retrieved,
                    flags=_flags(row["Close"]),
                )
            )
        return out

    def daily_ohlcv(
        self, instrument: str, start: date, end: date
    ) -> Result[Sequence[dict[str, Any]], ProviderError]:
        """Open, high, low, close and volume per day, from the same history call as
        ``daily``. Each missing field stays ``None``; nothing is filled in."""
        return self._run(self._daily_ohlcv, instrument, start, end)

    def _daily_ohlcv(
        self, instrument: str, start: date, end: date
    ) -> list[dict[str, Any]]:
        if not instrument:
            raise ProviderError(
                PROVIDER_ID, ErrorKind.BAD_DATA, "instrument is required"
            )
        if end < start:
            raise ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, "end before start")

        def load() -> Any:
            return self._call(
                self._backend.history, instrument, start, end + timedelta(days=1)
            )

        frame = self._cached("daily", (instrument, start, end), load)
        if frame is None or len(frame) == 0:
            raise ProviderError(
                PROVIDER_ID, ErrorKind.NOT_FOUND, f"no history for {instrument}"
            )
        out: list[dict[str, Any]] = []
        for ts, row in frame.iterrows():
            out.append(
                {
                    "as_of": _as_date(ts),
                    "open": _value(row["Open"]) if "Open" in row else None,
                    "high": _value(row["High"]) if "High" in row else None,
                    "low": _value(row["Low"]) if "Low" in row else None,
                    "volume": _value(row["Volume"]) if "Volume" in row else None,
                }
            )
        return out

    def _quote(self, instrument: str) -> list[Observation]:
        if not instrument:
            raise ProviderError(
                PROVIDER_ID, ErrorKind.BAD_DATA, "instrument is required"
            )
        info = self._cached(
            "quote", (instrument,), lambda: self._call(self._backend.info, instrument)
        )
        if not info:
            raise ProviderError(
                PROVIDER_ID, ErrorKind.NOT_FOUND, f"no quote for {instrument}"
            )
        retrieved = self._clock()
        raw_price = info.get("regularMarketPrice")
        raw_time = info.get("regularMarketTime")
        trade_time = _epoch(raw_time)
        as_of = trade_time.date() if trade_time else retrieved.date()
        flags = {FLAG_UNOFFICIAL, FLAG_DELAYED} | _flags(raw_price)
        return [
            Observation(
                source=PROVIDER_ID,
                series=instrument,
                as_of=as_of,
                value=_value(raw_price),
                retrieved_at=retrieved,
                flags=frozenset(flags),
            )
        ]

    def _expiries(self, underlying: str) -> list[date]:
        if not underlying:
            raise ProviderError(
                PROVIDER_ID, ErrorKind.BAD_DATA, "underlying is required"
            )
        raw = self._cached(
            "expiries",
            (underlying,),
            lambda: self._call(self._backend.expiries, underlying),
        )
        if not raw:
            raise ProviderError(
                PROVIDER_ID, ErrorKind.NOT_FOUND, f"no options for {underlying}"
            )
        out: list[date] = []
        for item in raw:
            try:
                out.append(date.fromisoformat(str(item)))
            except ValueError as exc:
                raise ProviderError(
                    PROVIDER_ID, ErrorKind.BAD_DATA, f"bad expiry {item!r}"
                ) from exc
        return out

    def _dividends(
        self, instrument: str, start: date, end: date
    ) -> list[DividendRecord]:
        if not instrument:
            raise ProviderError(
                PROVIDER_ID, ErrorKind.BAD_DATA, "instrument is required"
            )
        if end < start:
            raise ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, "end before start")
        series = self._cached(
            "dividends",
            (instrument,),
            lambda: self._call(self._backend.dividends, instrument),
        )
        retrieved = self._clock()
        out: list[DividendRecord] = []
        if series is None:
            return out
        for ts, raw in series.items():
            ex_date = _as_date(ts)
            if ex_date < start or ex_date > end:
                continue
            amount = _value(raw)
            if amount is not None and amount < 0:
                raise ProviderError(
                    PROVIDER_ID, ErrorKind.BAD_DATA, f"negative dividend {raw!r}"
                )
            out.append(
                DividendRecord(
                    source=PROVIDER_ID,
                    instrument=instrument,
                    ex_date=ex_date,
                    amount=amount,
                    as_of=ex_date,
                    retrieved_at=retrieved,
                    flags=frozenset(_flags(raw)),
                )
            )
        out.sort(key=lambda r: r.ex_date)
        return out

    def _chain(self, underlying: str, expiry: date) -> list[OptionQuote]:
        if not underlying:
            raise ProviderError(
                PROVIDER_ID, ErrorKind.BAD_DATA, "underlying is required"
            )
        chain = self._cached(
            "chain",
            (underlying, expiry),
            lambda: self._call(
                self._backend.option_chain, underlying, expiry.isoformat()
            ),
        )
        retrieved = self._clock()
        out: list[OptionQuote] = []
        for frame in (chain.calls, chain.puts):
            for _, row in frame.iterrows():
                _require(row, ("contractSymbol", "strike"))
                occ = _text(row["contractSymbol"])
                parsed_expiry, right = _parse_occ(occ)
                if parsed_expiry != expiry:
                    raise ProviderError(
                        PROVIDER_ID,
                        ErrorKind.BAD_DATA,
                        f"{occ} does not expire on {expiry.isoformat()}",
                    )
                trade_time = _as_datetime(_column(row, "lastTradeDate"))
                bid = _value(_column(row, "bid"))
                ask = _value(_column(row, "ask"))
                flags = {FLAG_UNOFFICIAL, FLAG_DELAYED}
                if bid is None or ask is None:
                    flags.add(FLAG_MISSING)
                if trade_time is None:
                    flags.add(FLAG_NO_TRADES)
                out.append(
                    OptionQuote(
                        source=PROVIDER_ID,
                        underlying=underlying,
                        occ_symbol=occ,
                        expiry=expiry,
                        strike=_value_required(row["strike"]),
                        right=right,
                        bid=bid,
                        ask=ask,
                        last=_value(_column(row, "lastPrice")),
                        volume=_int(_column(row, "volume")),
                        open_interest=_int(_column(row, "openInterest")),
                        implied_vol=_value(_column(row, "impliedVolatility")),
                        last_trade_time=trade_time,
                        as_of=trade_time.date() if trade_time else retrieved.date(),
                        retrieved_at=retrieved,
                        flags=frozenset(flags),
                    )
                )
        if not out:
            raise ProviderError(
                PROVIDER_ID, ErrorKind.NOT_FOUND, f"empty chain {underlying} {expiry}"
            )
        return out


# ---------------------------------------------------------------- helpers


def _column(row: Any, key: str) -> Any:
    """A column's value, or ``None`` when the library frame does not have it."""
    return row[key] if key in row.index else None


def _value_required(raw: Any) -> Decimal:
    value = _value(raw)
    if value is None:
        raise ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, f"missing value {raw!r}")
    return value


def _int(raw: Any) -> int | None:
    if _is_missing(raw):
        return None
    try:
        return int(raw)
    except (TypeError, ValueError) as exc:
        raise ProviderError(
            PROVIDER_ID, ErrorKind.BAD_DATA, f"bad int {raw!r}"
        ) from exc


_OCC = re.compile(r"^[A-Z]{1,6}(\d{2})(\d{2})(\d{2})([CP])\d{8}$")


def _parse_occ(symbol: str) -> tuple[date, Literal["C", "P"]]:
    """Expiry and right from an OCC contract symbol (root + YYMMDD + C|P + strike)."""
    match = _OCC.match(symbol)
    if match is None:
        raise ProviderError(
            PROVIDER_ID, ErrorKind.BAD_DATA, f"bad OCC symbol {symbol!r}"
        )
    yy, mm, dd, right = match.groups()
    try:
        expiry = date(2000 + int(yy), int(mm), int(dd))
    except ValueError as exc:
        raise ProviderError(
            PROVIDER_ID, ErrorKind.BAD_DATA, f"bad OCC date {symbol!r}"
        ) from exc
    return expiry, "C" if right == "C" else "P"


def _classify(exc: BaseException) -> ProviderError:
    """Map a library exception to a :class:`ProviderError` (never re-raised)."""
    name = type(exc).__name__
    if name == "YFRateLimitError" or "Too Many Requests" in str(exc):
        return ProviderError(PROVIDER_ID, ErrorKind.RATE_LIMITED, name)
    if name in {"YFTickerMissingError", "YFPricesMissingError", "YFTzMissingError"}:
        return ProviderError(PROVIDER_ID, ErrorKind.NOT_FOUND, name)
    if isinstance(exc, (OSError, TimeoutError, ConnectionError)):
        return ProviderError(PROVIDER_ID, ErrorKind.UNAVAILABLE, name)
    return ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, repr(exc))


def _flags(raw: Any) -> set[str]:
    """Flags for a value: ``missing`` when the library returned nothing usable."""
    flags = {FLAG_UNOFFICIAL, FLAG_DELAYED}
    if _is_missing(raw):
        flags.add(FLAG_MISSING)
    return flags


def _is_missing(raw: Any) -> bool:
    if raw is None:
        return True
    try:
        return bool(raw != raw)  # NaN and NaT are not equal to themselves
    except (TypeError, ValueError):
        return True


def _value(raw: Any) -> Decimal | None:
    if _is_missing(raw):
        return None
    try:
        value = Decimal(str(raw))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ProviderError(
            PROVIDER_ID, ErrorKind.BAD_DATA, f"bad number {raw!r}"
        ) from exc
    if value.is_nan():
        return None
    if not value.is_finite():
        raise ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, f"bad number {raw!r}")
    return value


def _require(row: Any, keys: tuple[str, ...]) -> None:
    missing = [k for k in keys if k not in row.index]
    if missing:
        raise ProviderError(
            PROVIDER_ID, ErrorKind.BAD_DATA, f"missing columns {missing}"
        )


def _as_date(ts: Any) -> date:
    if isinstance(ts, datetime):
        return ts.date()
    if isinstance(ts, date):
        return ts
    raise ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, f"bad index {ts!r}")


def _as_datetime(raw: Any) -> datetime | None:
    """A timezone-aware UTC datetime, or ``None`` when the library has no trade time."""
    if _is_missing(raw):
        return None
    if not isinstance(raw, datetime):
        raise ProviderError(PROVIDER_ID, ErrorKind.BAD_DATA, f"bad trade time {raw!r}")
    if raw.tzinfo is None:
        return raw.replace(tzinfo=UTC)
    return raw.astimezone(UTC)


def _epoch(raw: Any) -> datetime | None:
    if _is_missing(raw):
        return None
    try:
        return datetime.fromtimestamp(int(raw), tz=UTC)
    except (TypeError, ValueError, OverflowError, OSError) as exc:
        raise ProviderError(
            PROVIDER_ID, ErrorKind.BAD_DATA, f"bad epoch {raw!r}"
        ) from exc


def _text(raw: Any) -> str:
    if not isinstance(raw, str) or not raw:
        raise ProviderError(
            PROVIDER_ID, ErrorKind.BAD_DATA, f"bad contract symbol {raw!r}"
        )
    return raw
