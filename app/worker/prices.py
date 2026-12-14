"""Job: daily prices and FX after the close (#138, spec 05 ``prices_fx_daily``, D20).

Universe: every instrument with a trade in ``pf.trades``, every row of ``pf.watchlist``
and the benchmarks (``PRICE_BENCHMARKS``, default ``SPY,QQQ``, as the spec names them
for the chain job). FX: one ``<ccy>/USD`` rate per non-USD native currency of that
universe. Nothing else is fetched.

Window: ``[end - PRICES_LOOKBACK_DAYS, end]`` (default 7 days), where ``end`` is the
Toronto date of the slot. A backfill passes ``from`` and ``to`` (ISO dates) instead;
the same code path runs. Writes are upserts on the natural keys
(``market.prices_daily`` on ``(instrument_id, trade_date)``, ``market.fx_daily`` on
``(base, quote, rate_date)``), so a rerun does not duplicate rows.

Idempotency key ``prices_fx_daily:YYYY-MM-DD`` (the slot date). A second run for the
same date is a skipped no-op; a backfill over a different window must be started with
a different ``--slot``.

Provenance: every row keeps ``source`` and ``retrieved_at``. Only the close is stored
(the price source gives a daily close); open, high, low and volume stay NULL rather
than being guessed. Provider flags (``unofficial``, ``delayed``) and missing values are
written to ``jobs.data_quality`` for the run. A provider outage (unavailable or rate
limited) raises ``TransientError`` so the run is retried; ``terms`` and ``bad_data``
fail the run without retry. ``not_found`` is a flagged gap, not a failure.

Sources are injected (``make_job``); the registered job builds the real adapters from
``platform_data`` (yfinance for prices, FRED H.10 with yfinance fallback for FX).
"""

from __future__ import annotations

import datetime as dt
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from zoneinfo import ZoneInfo

import psycopg
from platform_data.provider import ErrorKind, Observation, ProviderError
from platform_data.result import Err

from app.market_symbols import SECTOR_SYMBOLS
from app.worker.config import conninfo
from app.worker.jobs import Job, TransientError, register, slot_key
from app.worker.quality import record_flags

NAME = "prices_fx_daily"
TZ = ZoneInfo("America/Toronto")
USD = "USD"
KEY_FX = "EUR"
RETRYABLE = {ErrorKind.UNAVAILABLE, ErrorKind.RATE_LIMITED}


@dataclass(frozen=True)
class MarketSources:
    prices: Any  # PriceSource: daily(instrument, start, end)
    fx: Any  # FxRateSource: daily(base, quote, start, end)


def default_sources() -> MarketSources:
    from platform_data.adapters.fred import FredProvider
    from platform_data.adapters.fx import FxDailySource
    from platform_data.adapters.yf import YFinanceSource

    yf = YFinanceSource()
    fred = FredProvider(api_key=os.environ.get("FRED_API_KEY") or None)
    return MarketSources(prices=yf, fx=FxDailySource(fred=fred, fallback=yf))


@dataclass(frozen=True)
class Universe:
    instruments: list[tuple[int, str, str]]  # (instrument_id, symbol, native currency)

    @property
    def currencies(self) -> list[str]:
        # EUR is always fetched: the PORT strip shows EURUSD whether or not EUR is held.
        return sorted({c for _, _, c in self.instruments if c != USD} | {KEY_FX})


def benchmarks(env: Mapping[str, str]) -> list[str]:
    raw = env.get("PRICE_BENCHMARKS", "SPY,QQQ")
    return [s.strip() for s in raw.split(",") if s.strip()]


def load_universe(conn: psycopg.Connection, env: Mapping[str, str]) -> Universe:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT i.id, COALESCE(y.value, i.display_symbol), i.native_currency
            FROM ref.instruments i
            LEFT JOIN ref.instrument_identifiers y
              ON y.instrument_id = i.id AND y.scheme = 'yahoo' AND y.valid_to IS NULL
            WHERE i.is_active
              AND (
                i.id IN (SELECT DISTINCT instrument_id FROM pf.trades)
                OR i.id IN (SELECT instrument_id FROM pf.watchlist)
                OR i.display_symbol = ANY(%s)
                OR i.kind IN ('index', 'crypto')
              )
            ORDER BY i.display_symbol
            """,
            (sorted(set(benchmarks(env)) | SECTOR_SYMBOLS),),
        )
        rows = [(int(r[0]), str(r[1]), str(r[2]).strip()) for r in cur.fetchall()]
    return Universe(rows)


def universe_of(conn: psycopg.Connection, ids: Sequence[int]) -> Universe:
    """The named active instruments only (used to fill a newly opened ticker)."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT i.id, COALESCE(y.value, i.display_symbol), i.native_currency
            FROM ref.instruments i
            LEFT JOIN ref.instrument_identifiers y
              ON y.instrument_id = i.id AND y.scheme = 'yahoo' AND y.valid_to IS NULL
            WHERE i.is_active AND i.id = ANY(%s) ORDER BY i.display_symbol
            """,
            (list(ids),),
        )
        return Universe(
            [(int(r[0]), str(r[1]), str(r[2]).strip()) for r in cur.fetchall()]
        )


def window(
    params: Mapping[str, Any], env: Mapping[str, str]
) -> tuple[dt.date, dt.date]:
    """``[start, end]``: ``to`` defaults to the slot's Toronto date, ``from`` to
    ``end`` minus ``PRICES_LOOKBACK_DAYS``."""
    slot_date = params["slot"].astimezone(TZ).date()
    end = dt.date.fromisoformat(params["to"]) if params.get("to") else slot_date
    lookback = int(env.get("PRICES_LOOKBACK_DAYS", "7"))
    start = (
        dt.date.fromisoformat(params["from"])
        if params.get("from")
        else end - dt.timedelta(days=lookback)
    )
    if start > end:
        raise ValueError(f"from {start} is after to {end}")
    return start, end


def _raise_for(error: ProviderError) -> None:
    if error.kind in RETRYABLE:
        raise TransientError(str(error))
    raise error


def upsert_prices(
    conn: psycopg.Connection, rows: Sequence[tuple[int, Observation, str]]
) -> int:
    """Upsert closes. ``rows`` are ``(instrument_id, observation, currency)``."""
    data = [
        (
            iid,
            obs.as_of,
            obs.value,
            obs.source,
            obs.retrieved_at,
            ccy,
        )
        for iid, obs, ccy in rows
        if obs.value is not None and obs.value >= 0
    ]
    if not data:
        return 0
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO market.prices_daily
                (instrument_id, trade_date, close, source, retrieved_at, currency)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT ON CONSTRAINT uq_prices_daily_key DO UPDATE
            SET close = EXCLUDED.close, source = EXCLUDED.source,
                retrieved_at = EXCLUDED.retrieved_at
            """,
            data,
        )
    return len(data)


def upsert_ohlcv(conn: psycopg.Connection, iid: int, bars: Sequence[dict]) -> int:
    """Fill open, high, low and volume on rows the close job already stored.

    Only existing trade dates are updated. A missing field is written as NULL, never
    estimated (the header shows n/a for it).
    """
    data = [
        (b["open"], b["high"], b["low"], b["volume"], iid, b["as_of"])
        for b in bars
        if any(b[k] is not None for k in ("open", "high", "low", "volume"))
    ]
    if not data:
        return 0
    with conn.cursor() as cur:
        cur.executemany(
            """
            UPDATE market.prices_daily
            SET open = %s, high = %s, low = %s, volume = %s
            WHERE instrument_id = %s AND trade_date = %s
            """,
            data,
        )
    return len(data)


def upsert_fx(conn: psycopg.Connection, base: str, obs: Sequence[Observation]) -> int:
    rows = [
        (base, USD, o.as_of, o.value, o.source, o.retrieved_at)
        for o in obs
        if o.value is not None and o.value > 0
    ]
    if not rows:
        return 0
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO market.fx_daily
                (base, quote, rate_date, rate, source, retrieved_at)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT ON CONSTRAINT uq_fx_daily_key DO UPDATE
            SET rate = EXCLUDED.rate, source = EXCLUDED.source,
                retrieved_at = EXCLUDED.retrieved_at
            """,
            rows,
        )
    return len(rows)


def run_prices_fx(
    conn: psycopg.Connection,
    sources: MarketSources,
    params: Mapping[str, Any],
    env: Mapping[str, str],
) -> dict[str, int]:
    """The job body. ``conn`` is the job's own connection; the caller commits."""
    start, end = window(params, env)
    run_id = params.get("run_id")
    only = params.get("only")
    universe = universe_of(conn, only) if only else load_universe(conn, env)
    flags: list[tuple[int | None, str, str | None]] = []
    counts = {
        "instruments": len(universe.instruments),
        "prices": 0,
        "fx": 0,
        "missing": 0,
    }

    price_rows: list[tuple[int, Observation, str]] = []
    for iid, symbol, ccy in universe.instruments:
        result = sources.prices.daily(symbol, start, end)
        if isinstance(result, Err):
            if result.error.kind is ErrorKind.NOT_FOUND:
                counts["missing"] += 1
                flags.append(
                    (iid, "missing", f"no price for {symbol}: {result.error.message}")
                )
                continue
            _raise_for(result.error)
        for obs in result.value:
            if obs.value is None:
                counts["missing"] += 1
                flags.append((iid, "missing", f"no close for {symbol} on {obs.as_of}"))
                continue
            price_rows.append((iid, obs, ccy))
            for f in sorted(obs.flags):
                flags.append((iid, f, f"{symbol} {obs.as_of}"))
    counts["prices"] = upsert_prices(conn, price_rows)

    # Open, high, low and volume from the same provider. A failure here is a flag,
    # not a failed run: the closes above are already stored.
    counts["ohlcv"] = 0
    ohlcv = getattr(sources.prices, "daily_ohlcv", None)
    if ohlcv is not None:
        for iid, symbol, _ccy in universe.instruments:
            result = ohlcv(symbol, start, end)
            if isinstance(result, Err):
                flags.append((iid, "ohlcv_failed", f"{symbol}: {result.error.message}"))
                continue
            counts["ohlcv"] += upsert_ohlcv(conn, iid, result.value)

    for ccy in universe.currencies:
        result = sources.fx.daily(ccy, USD, start, end)
        if isinstance(result, Err):
            if result.error.kind is ErrorKind.NOT_FOUND:
                counts["missing"] += 1
                flags.append(
                    (None, "missing", f"no {ccy}/USD rate: {result.error.message}")
                )
                continue
            _raise_for(result.error)
        counts["fx"] += upsert_fx(conn, ccy, result.value)
    counts["flags"] = record_flags(conn, run_id, flags)
    return counts


def make_job(
    sources_factory: Callable[[], MarketSources] = default_sources,
    env: Mapping[str, str] | None = None,
) -> Callable[[Mapping[str, Any]], dict[str, int]]:
    def fn(params: Mapping[str, Any]) -> dict[str, int]:
        cfg = dict(os.environ) if env is None else dict(env)
        sources = sources_factory()
        with psycopg.connect(conninfo()) as conn:
            counts = run_prices_fx(conn, sources, params, cfg)
            conn.commit()
        return counts

    return fn


JOB = register(Job(NAME, make_job(), slot_key(NAME, "day")))
