"""Job: daily option chain snapshot and surface build (#141, ``chain_snapshot``, D20).

Universe: the prices universe (holdings, watchlist, benchmarks) plus every active
equity or ETF instrument. For each underlying:

1. Snapshot the listed chain (the nearest ``CHAIN_MAX_EXPIRIES`` expiries, default 12,
   none under ``CHAIN_MIN_DAYS`` days, default 7) into
   ``market.option_chain_snapshots``. Contracts are created as ``ref.instruments`` of
   kind ``option`` plus ``ref.option_contracts`` on first sight. The vendor's own IV is
   kept as ``iv_vendor`` and is not used for the fit.
2. Fit the surface. Per expiry: a put-call parity forward (``fit_forward``), then the
   out-of-the-money side's mid turned into an implied vol with Black-Scholes at the
   forward-implied carry. SVI per slice with the arbitrage checks and the
   raw-interpolation fallback (``fit_surface``). Stores ``vol_surfaces`` and
   ``vol_surface_inputs``, the delta grid (``vol_grid_daily``) and the daily metrics
   (``vol_metrics_daily``).

Rates: the Treasury par curve (``UST_PAR``) for the slot date is read from
``market.yield_curves``, fetched through the Treasury adapter and stored when missing,
and interpolated linearly to each expiry. Par yields are percent; the fit uses
ln(1 + y/100).

Known limits, written to the run's data-quality flags so none is silent:

- no discrete dividend schedule yet (the implied borrow absorbs the dividends);
- IVs are European Black-Scholes at the forward-implied carry, not the per-contract CRR
  de-Americanisation (#107), which matters little for out-of-the-money quotes;
- IV rank and percentile stay empty until 252 daily IV30 values are stored.

Idempotency key ``chain_snapshot:YYYY-MM-DD``. Writes use fixed per-slot timestamps and
``ON CONFLICT DO NOTHING``, so a rerun does not duplicate rows. Sources are injected
(``make_job``); the registered job builds the real adapters.
"""

from __future__ import annotations

import datetime as dt
import math
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import psycopg
from options_platform.domain import OptionType
from options_platform.pricing.implied_vol import bsm_implied_vol
from options_platform.surface.forwards import ForwardFit, fit_forward
from options_platform.surface.metrics import (
    TENORS_YEARS,
    atm_iv,
    expected_move,
    historical_vol,
    iv_rank_percentile,
    risk_reversal_and_fly,
    vol_grid,
)
from options_platform.surface.svi import SliceInput, fit_surface
from platform_data.provider import ErrorKind, ProviderError
from platform_data.records import OptionQuote
from platform_data.result import Err
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.api.db.models_market import (
    OptionChainSnapshot,
    PriceDaily,
    VolGridDaily,
    VolMetricsDaily,
    YieldCurve,
)
from app.api.db.models_market import VolSurfaceInput as VolSurfaceInputRow
from app.api.db.models_ref import Instrument, OptionContract
from app.api.db.vol_surface_store import store_vol_surface
from app.api.option_marks import mark_and_store_option
from app.worker import prices as _prices_mod  # cycle: prices imports jobs
from app.worker.config import conninfo
from app.worker.jobs import Job, TransientError, register, slot_key, slot_trading_date
from app.worker.quality import record_flags

NAME = "chain_snapshot"
TZ = ZoneInfo("America/Toronto")
CURVE_ID = "UST_PAR"
RETRYABLE = {ErrorKind.UNAVAILABLE, ErrorKind.RATE_LIMITED}
MIN_STRIKES = 5  # strikes with a usable IV for an expiry to enter the fit
MAX_SPOT_AGE_DAYS = 5

Flag = tuple[int | None, str, str | None]


@dataclass(frozen=True)
class ChainSources:
    chains: Any  # ChainSource: expiries(symbol), chain(symbol, expiry)
    curve: Any  # CurveSource: curve(curve_id, as_of)


def default_sources() -> ChainSources:
    from platform_data.adapters.fred import FredProvider
    from platform_data.adapters.treasury import (
        TreasuryCurveProvider,
        TreasuryCurveSource,
    )
    from platform_data.adapters.yf import YFinanceSource

    fred = FredProvider(api_key=os.environ.get("FRED_API_KEY") or None)
    return ChainSources(
        chains=YFinanceSource(),
        curve=TreasuryCurveSource(TreasuryCurveProvider(), fred),
    )


def _session() -> Session:
    engine = create_engine(
        "postgresql+psycopg://", creator=lambda: psycopg.connect(conninfo())
    )
    return Session(engine)


def _raise_for(error: ProviderError) -> None:
    if error.kind in RETRYABLE:
        raise TransientError(str(error))
    raise error


# ------------------------------------------------------------------- rates


def tenor_months(series: str) -> int | None:
    """``UST_PAR:3M`` is 3, ``UST_PAR:10Y`` is 120, ``UST_PAR:1.5M`` is None."""
    label = series.split(":", 1)[1]
    try:
        n = float(label[:-1])
    except ValueError:
        return None
    months = n * 12 if label.endswith("Y") else n
    return int(months) if months == int(months) else None


def load_curve(
    session: Session, sources: ChainSources, day: dt.date, flags: list[Flag]
) -> list[tuple[float, float]]:
    """(years, continuous rate) points for ``day``; fetched and stored if missing."""
    rows = session.execute(
        select(YieldCurve.tenor_months, YieldCurve.rate).where(
            YieldCurve.curve_id == CURVE_ID, YieldCurve.curve_date == day
        )
    ).all()
    if not rows:
        result = sources.curve.curve(CURVE_ID, day)
        if isinstance(result, Err):
            flags.append(
                (
                    None,
                    "missing",
                    f"no {CURVE_ID} curve for {day}: {result.error.message}",
                )
            )
            if result.error.kind in RETRYABLE:
                raise TransientError(str(result.error))
        for obs in [] if isinstance(result, Err) else result.value:
            months = tenor_months(obs.series)
            if obs.value is None or months is None:
                continue
            session.execute(
                insert(YieldCurve)
                .values(
                    curve_id=CURVE_ID,
                    curve_date=day,
                    tenor_months=months,
                    rate=obs.value,
                    source=obs.source,
                    retrieved_at=obs.retrieved_at,
                )
                .on_conflict_do_nothing(constraint="uq_yield_curves_key")
            )
        session.flush()
        rows = session.execute(
            select(YieldCurve.tenor_months, YieldCurve.rate).where(
                YieldCurve.curve_id == CURVE_ID, YieldCurve.curve_date == day
            )
        ).all()
    if not rows:
        # Treasury publishes late in the day: use the latest stored curve from the last
        # few days rather than building no surface, and flag it.
        latest = session.scalar(
            select(func.max(YieldCurve.curve_date)).where(
                YieldCurve.curve_id == CURVE_ID,
                YieldCurve.curve_date <= day,
                YieldCurve.curve_date >= day - dt.timedelta(days=MAX_SPOT_AGE_DAYS),
            )
        )
        if latest is not None:
            rows = session.execute(
                select(YieldCurve.tenor_months, YieldCurve.rate).where(
                    YieldCurve.curve_id == CURVE_ID, YieldCurve.curve_date == latest
                )
            ).all()
            flags.append(
                (
                    None,
                    "stale_curve",
                    f"{CURVE_ID} curve for {day} unavailable; used {latest}",
                )
            )
    return sorted((m / 12, math.log1p(float(r) / 100)) for m, r in rows)


def rate_at(curve: Sequence[tuple[float, float]], years: float) -> float:
    """Linear interpolation, flat beyond the ends. The curve must not be empty."""
    if years <= curve[0][0]:
        return curve[0][1]
    for (t0, r0), (t1, r1) in zip(curve, curve[1:], strict=False):
        if years <= t1:
            return r0 + (r1 - r0) * (years - t0) / (t1 - t0)
    return curve[-1][1]


# ------------------------------------------------------------- chain store


def ensure_contracts(
    session: Session, quotes: Sequence[OptionQuote], underlying_id: int, currency: str
) -> dict[str, int]:
    """Instrument ids by OCC symbol; contracts missing from ``ref`` are created."""
    symbols = [q.occ_symbol for q in quotes]
    ids = dict(
        session.execute(
            select(Instrument.display_symbol, Instrument.id).where(
                Instrument.kind == "option", Instrument.display_symbol.in_(symbols)
            )
        ).all()
    )
    for q in quotes:
        if q.occ_symbol in ids:
            continue
        inst = Instrument(
            kind="option",
            display_symbol=q.occ_symbol,
            name=f"{q.underlying} {q.expiry} {q.strike} {q.right}",
            native_currency=currency,
            source=q.source,
            retrieved_at=q.retrieved_at,
        )
        session.add(inst)
        session.flush()
        session.add(
            OptionContract(
                instrument_id=inst.id,
                underlying_instrument_id=underlying_id,
                right=q.right,
                strike=q.strike,
                expiry=q.expiry,
                style="American",
                source=q.source,
                retrieved_at=q.retrieved_at,
            )
        )
        ids[q.occ_symbol] = inst.id
    session.flush()
    return ids


def store_snapshot(
    session: Session,
    quotes: Sequence[OptionQuote],
    ids: Mapping[str, int],
    underlying_id: int,
    currency: str,
    snapshot_ts: dt.datetime,
) -> int:
    rows = [
        {
            "underlying_id": underlying_id,
            "snapshot_ts": snapshot_ts,
            "contract_id": ids[q.occ_symbol],
            "bid": q.bid,
            "ask": q.ask,
            "last": q.last,
            "volume": q.volume,
            "open_interest": q.open_interest,
            "iv_vendor": q.implied_vol,
            "last_trade_time": q.last_trade_time,
            "currency": currency,
            "source": q.source,
            "retrieved_at": q.retrieved_at,
        }
        for q in quotes
    ]
    if rows:
        session.execute(
            insert(OptionChainSnapshot)
            .values(rows)
            .on_conflict_do_nothing(constraint="uq_option_chain_key")
        )
    return len(rows)


# --------------------------------------------------------------- the fit


def mid(q: OptionQuote) -> float | None:
    if q.bid is None or q.ask is None or q.bid <= 0 or q.ask < q.bid:
        return None
    return float((q.bid + q.ask) / 2)


@dataclass(frozen=True)
class ExpiryFit:
    slice: SliceInput
    forward: ForwardFit
    expiry: dt.date
    rate: float


def fit_expiry(
    quotes: Sequence[OptionQuote],
    spot: float,
    years: float,
    rate: float,
    expiry: dt.date,
) -> ExpiryFit:
    """Parity forward, then one IV per strike from the out-of-the-money mid.

    Raises ValueError when the forward or too few strikes cannot be fitted.
    """
    calls = {float(q.strike): mid(q) for q in quotes if q.right == "C"}
    puts = {float(q.strike): mid(q) for q in quotes if q.right == "P"}
    pairs = [
        (k, calls[k], puts[k])
        for k in sorted(calls.keys() & puts.keys())
        if calls[k] is not None and puts[k] is not None
    ]
    fwd = fit_forward(spot, years, rate, pairs)
    # The close is older than the chain quotes, so rate - ln(F/close)/T is not a
    # dividend yield. Align the spot to the quotes' parity forward (S = F e^(-rT)),
    # refit so the implied dividend and borrow are measured against it, and set carry=0.
    spot = fwd.forward * math.exp(-rate * years)
    fwd = fit_forward(spot, years, rate, pairs)
    carry = 0.0
    strikes: list[float] = []
    ivs: list[float] = []
    for k in sorted(calls.keys() | puts.keys()):
        right, price = ("P", puts.get(k)) if k < fwd.forward else ("C", calls.get(k))
        if price is None:
            continue
        try:
            iv = bsm_implied_vol(
                price,
                spot,
                k,
                years,
                rate,
                OptionType.PUT if right == "P" else OptionType.CALL,
                carry,
            )
        except ValueError:
            continue
        strikes.append(k)
        ivs.append(iv)
    if len(strikes) < MIN_STRIKES:
        raise ValueError(f"only {len(strikes)} strikes with an implied vol")
    return ExpiryFit(
        SliceInput(years, fwd.forward, tuple(strikes), tuple(ivs)), fwd, expiry, rate
    )


def latest_close(
    session: Session, iid: int, day: dt.date
) -> tuple[float, dt.date] | None:
    row = session.execute(
        select(PriceDaily.close, PriceDaily.trade_date)
        .where(PriceDaily.instrument_id == iid, PriceDaily.trade_date <= day)
        .order_by(PriceDaily.trade_date.desc())
        .limit(1)
    ).first()
    if row is None or (day - row[1]).days > MAX_SPOT_AGE_DAYS:
        return None
    return float(row[0]), row[1]


def closes(session: Session, iid: int, day: dt.date) -> list[float]:
    rows = session.execute(
        select(PriceDaily.close)
        .where(PriceDaily.instrument_id == iid, PriceDaily.trade_date <= day)
        .order_by(PriceDaily.trade_date.desc())
        .limit(60)
    ).all()
    return [float(r[0]) for r in reversed(rows)]


def _q(x: float, places: int = 8) -> Decimal:
    return Decimal(repr(float(x))).quantize(Decimal(1).scaleb(-places))


def build_surface(
    session: Session,
    underlying_id: int,
    day: dt.date,
    as_of_ts: dt.datetime,
    fits: Sequence[ExpiryFit],
    spot: float,
    source: str,
    flags: list[Flag],
    symbol: str,
) -> None:
    surface = fit_surface([f.slice for f in fits])
    expiry_dates = {f.slice.expiry_years: f.expiry for f in fits}
    sid = store_vol_surface(
        session,
        underlying_id=underlying_id,
        as_of_ts=as_of_ts,
        surface=surface,
        inputs=[f.slice for f in fits],
        expiry_dates=expiry_dates,
        source=source,
    )
    by_expiry = {f.expiry: f for f in fits}
    for row in session.scalars(
        select(VolSurfaceInputRow).where(VolSurfaceInputRow.surface_id == sid)
    ):
        f = by_expiry[row.expiry]
        row.parity_residual = _q(f.forward.residual)
        row.rate = _q(f.rate)
        row.rate_curve_date = day
        row.implied_dividend = _q(f.forward.implied_dividend_pv)
        row.borrow = _q(f.forward.borrow)
        if f.forward.gap_flag or f.forward.hard_to_borrow:
            flags.append(
                (
                    underlying_id,
                    "dividend_gap" if f.forward.gap_flag else "hard_to_borrow",
                    f"{symbol} {f.expiry}",
                )
            )
    if not surface.passed:
        flags.append(
            (
                underlying_id,
                "arbitrage",
                f"{symbol}: {'; '.join(surface.reasons)[:300]}",
            )
        )

    for tenor, points in vol_grid(surface).items():
        for bucket, p in points.items():
            if p.iv is None:
                continue
            session.execute(
                insert(VolGridDaily)
                .values(
                    underlying_id=underlying_id,
                    grid_date=day,
                    tenor=tenor,
                    delta_bucket=bucket,
                    iv=_q(p.iv),
                    source=source,
                )
                .on_conflict_do_nothing(constraint="uq_vol_grid_daily_key")
            )

    t30, t90 = TENORS_YEARS["1M"], TENORS_YEARS["3M"]
    iv30 = atm_iv(surface, t30) if surface.expiries[0] <= t30 else None
    iv90 = atm_iv(surface, t90) if surface.expiries[0] <= t90 else None
    skew = risk_reversal_and_fly(surface, t30) if iv30 is not None else {}
    history = [
        float(r[0])
        for r in session.execute(
            select(VolMetricsDaily.iv30)
            .where(
                VolMetricsDaily.underlying_id == underlying_id,
                VolMetricsDaily.metrics_date < day,
                VolMetricsDaily.iv30.is_not(None),
            )
            .order_by(VolMetricsDaily.metrics_date)
        ).all()
    ]
    rank = (
        iv_rank_percentile(history + ([iv30] if iv30 is not None else []), iv30)
        if iv30 is not None
        else None
    )
    moves = []
    for f in fits:
        iv = atm_iv(surface, f.slice.expiry_years)
        absolute = expected_move(spot, iv, f.slice.expiry_years)
        moves.append(
            {
                "expiry": f.expiry.isoformat(),
                "move_pct": format(_q(iv * math.sqrt(f.slice.expiry_years)), "f"),
                "move_abs": format(_q(absolute, 4), "f"),
            }
        )
    hv = historical_vol(closes(session, underlying_id, day))
    session.execute(
        insert(VolMetricsDaily)
        .values(
            underlying_id=underlying_id,
            metrics_date=day,
            iv30=None if iv30 is None else _q(iv30),
            iv90=None if iv90 is None else _q(iv90),
            hv20=None if hv is None else _q(hv),
            iv_rank=_q(rank.rank) if rank and rank.rank is not None else None,
            iv_percentile=_q(rank.percentile)
            if rank and rank.percentile is not None
            else None,
            rr25=None
            if skew.get("risk_reversal_25d") is None
            else _q(skew["risk_reversal_25d"]),
            fly25=None
            if skew.get("butterfly_25d") is None
            else _q(skew["butterfly_25d"]),
            term_ratio=None
            if iv30 is None or iv90 is None or iv30 == 0
            else _q(iv90 / iv30),
            expected_move=moves,
            source=source,
        )
        .on_conflict_do_nothing(constraint="uq_vol_metrics_daily_key")
    )


# ----------------------------------------------------------------- the job


def _chain_universe(
    conn: psycopg.Connection, env: Mapping[str, str]
) -> list[tuple[int, str, str]]:
    """The prices universe plus every active equity or ETF the terminal knows.

    A ticker opened on SURF is created as an instrument, so it gets a chain from the
    next run without being a holding or a watchlist entry.
    """
    # The prices universe also carries index and crypto rows (and any held bond or
    # option); none of them has a listed chain. Keep its yahoo symbols and order.
    loaded = list(_prices_mod.load_universe(conn, env).instruments)
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id FROM ref.instruments"
            " WHERE id = ANY(%s) AND kind IN ('equity', 'etf')",
            ([iid for iid, _, _ in loaded],),
        )
        optionable = {int(r[0]) for r in cur.fetchall()}
        base = [u for u in loaded if u[0] in optionable]
        seen = {iid for iid, _, _ in base}
        cur.execute(
            """
            SELECT id, display_symbol, native_currency FROM ref.instruments
            WHERE is_active AND kind IN ('equity', 'etf') ORDER BY display_symbol
            """
        )
        extra = [
            (int(r[0]), str(r[1]), str(r[2]).strip())
            for r in cur.fetchall()
            if int(r[0]) not in seen
        ]
    return base + extra


def run_chain_snapshot(
    session: Session,
    conn: psycopg.Connection,
    sources: ChainSources,
    params: Mapping[str, Any],
    env: Mapping[str, str],
) -> dict[str, int]:
    slot: dt.datetime = params["slot"].astimezone(TZ)
    day = (
        dt.date.fromisoformat(params["to"])
        if params.get("to")
        else slot_trading_date(slot)
    )
    snapshot_ts = (
        dt.datetime.fromisoformat(params["snapshot_ts"])
        if params.get("snapshot_ts")
        else dt.datetime.combine(day, dt.time(16, 30), tzinfo=TZ)
    )
    max_expiries = int(env.get("CHAIN_MAX_EXPIRIES", "12"))
    min_days = int(env.get("CHAIN_MIN_DAYS", "7"))
    flags: list[Flag] = [
        (
            None,
            "no_dividend_schedule",
            "forwards use no discrete dividends; borrow absorbs them",
        ),
        (
            None,
            "no_deamericanisation",
            "IV is European Black-Scholes at the forward-implied carry (#107)",
        ),
    ]
    counts = {"underlyings": 0, "contracts": 0, "surfaces": 0, "skipped": 0}
    universe = _chain_universe(conn, env)
    if params.get("only"):
        universe = [u for u in universe if u[0] in set(params["only"])]
    curve = load_curve(session, sources, day, flags)
    session.commit()
    for iid, symbol, currency in universe:
        traded_contracts = session.execute(
            text(
                "SELECT oc.instrument_id, oc.expiry "
                "FROM ref.option_contracts oc "
                "WHERE oc.underlying_instrument_id = :u AND oc.expiry >= :d "
                "AND EXISTS ("
                "SELECT 1 FROM pf.trades t WHERE t.instrument_id = oc.instrument_id)"
            ),
            {"u": iid, "d": day},
        ).all()
        try:
            expiries = _expiries(sources, symbol, day, min_days, max_expiries)
        except ProviderError as exc:
            if exc.kind is ErrorKind.NOT_FOUND:
                counts["skipped"] += 1
                flags.append((iid, "missing", f"no listed options for {symbol}"))
                continue
            _raise_for(exc)
            continue
        held_expiries = {r[1] for r in traded_contracts}
        if held_expiries:
            expiries = sorted(set(expiries) | held_expiries)
        if not expiries:
            counts["skipped"] += 1
            flags.append((iid, "missing", f"no usable expiries for {symbol}"))
            continue
        counts["underlyings"] += 1
        spot = latest_close(session, iid, day)
        fits: list[ExpiryFit] = []
        source = "yfinance"
        for expiry in expiries:
            result = sources.chains.chain(symbol, expiry)
            if isinstance(result, Err):
                if result.error.kind is ErrorKind.NOT_FOUND:
                    flags.append((iid, "missing", f"no chain for {symbol} {expiry}"))
                    continue
                _raise_for(result.error)
            quotes = list(result.value)
            if not quotes:
                continue
            source = quotes[0].source
            ids = ensure_contracts(session, quotes, iid, currency)
            counts["contracts"] += store_snapshot(
                session, quotes, ids, iid, currency, snapshot_ts
            )
            if spot is None or not curve:
                continue
            years = (expiry - day).days / 365
            try:
                fits.append(
                    fit_expiry(quotes, spot[0], years, rate_at(curve, years), expiry)
                )
            except ValueError as exc:
                flags.append((iid, "bad_data", f"{symbol} {expiry}: {exc}"))
        if spot is None:
            flags.append(
                (iid, "missing", f"no recent close for {symbol}: surface not built")
            )
        elif not curve:
            flags.append(
                (iid, "missing", f"no rate curve: surface not built for {symbol}")
            )
        elif fits:
            build_surface(
                session, iid, day, snapshot_ts, fits, spot[0], source, flags, symbol
            )
            counts["surfaces"] += 1
        session.flush()
        for cid, _ in traded_contracts:
            mark_and_store_option(session, int(cid), as_of=day)
        session.commit()
    counts["flags"] = record_flags(conn, params.get("run_id"), flags)
    return counts


def _expiries(
    sources: ChainSources, symbol: str, day: dt.date, min_days: int, limit: int
) -> list[dt.date]:
    result = sources.chains.expiries(symbol)
    if isinstance(result, Err):
        raise result.error
    return [e for e in sorted(result.value) if (e - day).days >= min_days][:limit]


def make_job(
    sources_factory: Callable[[], ChainSources] = default_sources,
    env: Mapping[str, str] | None = None,
) -> Callable[[Mapping[str, Any]], dict[str, int]]:
    def fn(params: Mapping[str, Any]) -> dict[str, int]:
        cfg = dict(os.environ) if env is None else dict(env)
        sources = sources_factory()
        with psycopg.connect(conninfo()) as conn, _session() as session:
            counts = run_chain_snapshot(session, conn, sources, params, cfg)
            conn.commit()
        return counts

    return fn


JOB = register(Job(NAME, make_job(), slot_key(NAME, "day")))
