"""Option mark computation, persistence, and on-demand snapshot loading (D10).

Bridges ``market.option_chain_snapshots`` and ``options_platform.marks.OptionMarker``
to ``market.marks`` so held options are valued consistently in PORT, warnings, and
nightly NAV revalue.
"""

from __future__ import annotations

import datetime as dt
import time
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from options_platform.domain import (
    ExerciseStyle,
    Provenance,
)
from options_platform.domain import (
    OptionContract as DomainContract,
)
from options_platform.domain import (
    OptionQuote as DomainQuote,
)
from options_platform.domain import (
    OptionType as DomainOptionType,
)
from options_platform.marks import OptionMarker
from platform_data.result import Err
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.api.db.models_market import Mark, OptionChainSnapshot, PriceDaily, YieldCurve
from app.api.db.models_ref import Instrument, OptionContract

TZ = ZoneInfo("America/Toronto")

# Smallest implied vol accepted from a vendor snapshot. Dead chains come through with
# IV 0.00001; such an IV must not price a rejected quote.
MIN_IV = 0.001
CURVE_ID = "UST_PAR"
RETRY_AFTER_S = 600.0
_failed_fetches: dict[int, float] = {}


@dataclass(frozen=True)
class OptionMarkResult:
    instrument_id: int
    mark_date: dt.date
    value: Decimal
    currency: str
    method: str
    quote_acceptance: str | None
    model_inputs_hash: str | None
    source: str
    retrieved_at: dt.datetime


def _today() -> dt.date:
    return dt.datetime.now(TZ).date()


def _underlying_spot(
    session: Session, underlying_id: int, as_of: dt.date
) -> float | None:
    close = session.scalar(
        select(PriceDaily.close)
        .where(
            PriceDaily.instrument_id == underlying_id,
            PriceDaily.trade_date <= as_of,
        )
        .order_by(PriceDaily.trade_date.desc())
        .limit(1)
    )
    if close is not None and close > 0:
        return float(close)
    # Fallback to latest intraday quote if no daily close is stored yet.
    q_last = session.execute(
        text(
            "SELECT last FROM market.quote_history "
            "WHERE instrument_id = :i AND last > 0 "
            "ORDER BY quoted_at DESC LIMIT 1"
        ),
        {"i": underlying_id},
    ).scalar()
    if q_last is not None and Decimal(q_last) > 0:
        return float(q_last)
    return None


def _live_spot(session: Session, underlying_id: int, day: dt.date) -> float | None:
    """Newest positive quote stored for the underlying on ``day`` (Toronto date)."""
    start = dt.datetime.combine(day, dt.time.min, tzinfo=TZ)
    last = session.execute(
        text(
            "SELECT last FROM market.quote_history "
            "WHERE instrument_id = :i AND last > 0 AND quoted_at >= :start "
            "ORDER BY quoted_at DESC LIMIT 1"
        ),
        {"i": underlying_id, "start": start},
    ).scalar()
    return float(last) if last is not None else None


def _rate_for(session: Session, as_of: dt.date, t_years: float) -> float:
    import math

    latest_date = session.scalar(
        select(func.max(YieldCurve.curve_date)).where(
            YieldCurve.curve_id == CURVE_ID,
            YieldCurve.curve_date <= as_of,
        )
    )
    if latest_date is None:
        return 0.0
    rows = session.execute(
        select(YieldCurve.tenor_months, YieldCurve.rate)
        .where(
            YieldCurve.curve_id == CURVE_ID,
            YieldCurve.curve_date == latest_date,
        )
        .order_by(YieldCurve.tenor_months)
    ).all()
    if not rows:
        return 0.0
    points = [
        (float(m) / 12.0, math.log1p(float(r) / 100.0))
        for m, r in rows
        if float(r) > -100
    ]
    if not points:
        return 0.0
    if t_years <= points[0][0]:
        return points[0][1]
    for (t0, r0), (t1, r1) in zip(points, points[1:], strict=False):
        if t_years <= t1 and t1 > t0:
            return r0 + (r1 - r0) * (t_years - t0) / (t1 - t0)
    return points[-1][1]


def mark_option_from_snapshot(
    session: Session, contract_id: int, as_of: dt.date | None = None
) -> OptionMarkResult | None:
    """Compute an option mark from its latest stored snapshot using ``OptionMarker``."""
    oc = session.get(OptionContract, contract_id)
    inst = session.get(Instrument, contract_id) if oc is not None else None
    underlying = (
        session.get(Instrument, oc.underlying_instrument_id) if oc is not None else None
    )
    if oc is None or inst is None or underlying is None:
        return None

    ref_date = as_of or _today()
    if oc.expiry < ref_date:
        return None

    stmt = select(OptionChainSnapshot).where(
        OptionChainSnapshot.contract_id == contract_id
    )
    if as_of is not None:
        end_ts = dt.datetime.combine(
            as_of + dt.timedelta(days=1), dt.time.min, tzinfo=TZ
        )
        stmt = stmt.where(OptionChainSnapshot.snapshot_ts < end_ts)
    snap = session.scalar(
        stmt.order_by(OptionChainSnapshot.snapshot_ts.desc()).limit(1)
    )
    if snap is None:
        return None

    mark_date = snap.snapshot_ts.astimezone(TZ).date()
    if oc.expiry < mark_date:
        return None

    spot = None
    if as_of is None and mark_date == ref_date:
        # Live mark for today: use the newest intraday quote for the underlying (#674).
        spot = _live_spot(session, oc.underlying_instrument_id, mark_date)
    if spot is None:
        spot = _underlying_spot(session, oc.underlying_instrument_id, mark_date)
    if spot is None or spot <= 0:
        return None

    t_years = max((oc.expiry - mark_date).days, 0) / 365.0
    rate = _rate_for(session, mark_date, t_years)

    # Last accepted IV for model fallback when the quote is rejected.
    iv_snap = (
        snap
        if snap.iv_vendor is not None and snap.iv_vendor >= MIN_IV
        else session.scalar(
            select(OptionChainSnapshot)
            .where(
                OptionChainSnapshot.contract_id == contract_id,
                OptionChainSnapshot.iv_vendor.is_not(None),
                OptionChainSnapshot.iv_vendor >= MIN_IV,
            )
            .order_by(OptionChainSnapshot.snapshot_ts.desc())
            .limit(1)
        )
    )
    last_iv = (
        float(iv_snap.iv_vendor)
        if iv_snap is not None
        and iv_snap.iv_vendor is not None
        and iv_snap.iv_vendor >= MIN_IV
        else None
    )
    last_iv_date = (
        iv_snap.snapshot_ts.astimezone(TZ).date() if iv_snap is not None else None
    )

    domain_contract = DomainContract(
        underlying=underlying.display_symbol,
        expiration=oc.expiry,
        strike=Decimal(oc.strike),
        option_type=(
            DomainOptionType.CALL if oc.right == "C" else DomainOptionType.PUT
        ),
        exercise_style=(
            ExerciseStyle.AMERICAN if oc.style == "American" else ExerciseStyle.EUROPEAN
        ),
        contract_multiplier=oc.multiplier,
        contract_multiplier_provenance=Provenance.CONVENTION,
    )

    crossed = snap.bid is not None and snap.ask is not None and snap.bid > snap.ask
    bid_val = None if crossed else snap.bid
    ask_val = None if crossed else snap.ask

    prov = (
        Provenance.YFINANCE
        if snap.source.startswith("yfinance")
        else Provenance.UNKNOWN
    )
    domain_quote = DomainQuote(
        contract=domain_contract,
        timestamp=snap.snapshot_ts,
        timestamp_provenance=prov,
        bid=bid_val,
        ask=ask_val,
        last=snap.last,
        implied_volatility=last_iv,
    )

    marked = OptionMarker().mark(
        domain_quote,
        spot=spot,
        as_of=mark_date,
        rate=rate,
        last_accepted_iv=last_iv,
        last_accepted_iv_date=last_iv_date,
    )
    if marked.value is None:
        return None

    rejection = "crossed market" if crossed else marked.quote_rejection
    return OptionMarkResult(
        instrument_id=contract_id,
        mark_date=mark_date,
        value=marked.value,
        currency=(snap.currency or inst.native_currency or "USD").upper(),
        method=marked.method.value,
        quote_acceptance="accepted" if rejection is None else f"rejected: {rejection}",
        model_inputs_hash=marked.inputs_hash,
        source=marked.source,
        retrieved_at=snap.retrieved_at,
    )


def upsert_option_mark(session: Session, res: OptionMarkResult) -> None:
    """Insert or update one option mark in ``market.marks``."""
    stmt = (
        insert(Mark)
        .values(
            instrument_id=res.instrument_id,
            mark_date=res.mark_date,
            value=res.value,
            currency=res.currency,
            method=res.method,
            quote_acceptance=res.quote_acceptance,
            model_inputs_hash=res.model_inputs_hash,
            source=res.source,
            retrieved_at=res.retrieved_at,
        )
        .on_conflict_do_update(
            constraint="uq_marks_key",
            set_={
                "value": res.value,
                "currency": res.currency,
                "quote_acceptance": res.quote_acceptance,
                "model_inputs_hash": res.model_inputs_hash,
                "source": res.source,
                "retrieved_at": res.retrieved_at,
            },
        )
    )
    session.execute(stmt)


def mark_and_store_option(
    session: Session, contract_id: int, as_of: dt.date | None = None
) -> OptionMarkResult | None:
    res = mark_option_from_snapshot(session, contract_id, as_of)
    if res is not None:
        upsert_option_mark(session, res)
    return res


def ensure_option_snapshot_and_mark(
    session: Session,
    contract_id: int,
    *,
    chains_source: Any | None = None,
    quote_fetch: Any | None = None,
) -> bool:
    """Ensure ``contract_id`` has a snapshot and mark, fetching its expiry on demand.

    Never raises: provider failures are cached briefly and return ``False`` so trade
    booking and detail routes stay responsive.
    """
    oc = session.get(OptionContract, contract_id)
    if oc is None:
        return False
    underlying = session.get(Instrument, oc.underlying_instrument_id)
    if underlying is None:
        return False

    # First try computing from any existing snapshot.
    if mark_and_store_option(session, contract_id) is not None:
        session.commit()
        return True

    # If a snapshot already exists, don't re-fetch; just report whether we could mark.
    has_snap = session.scalar(
        select(OptionChainSnapshot.id)
        .where(OptionChainSnapshot.contract_id == contract_id)
        .limit(1)
    )
    if has_snap is not None:
        return False

    last_fail = _failed_fetches.get(contract_id)
    if last_fail is not None and time.monotonic() - last_fail < RETRY_AFTER_S:
        return False

    try:
        if chains_source is None:
            from platform_data.adapters.yf import YFinanceSource

            chains_source = YFinanceSource()
        result = chains_source.chain(underlying.display_symbol, oc.expiry)
        if isinstance(result, Err):
            _failed_fetches[contract_id] = time.monotonic()
            return False
        quotes = list(result.value)
        if not quotes:
            _failed_fetches[contract_id] = time.monotonic()
            return False

        snap_ts = dt.datetime.now(dt.UTC).replace(microsecond=0)
        symbols = [q.occ_symbol for q in quotes]
        existing_ids = dict(
            session.execute(
                select(Instrument.display_symbol, Instrument.id).where(
                    Instrument.kind == "option",
                    Instrument.display_symbol.in_(symbols),
                )
            ).all()
        )
        for q in quotes:
            if q.occ_symbol in existing_ids:
                continue
            inst = Instrument(
                kind="option",
                display_symbol=q.occ_symbol,
                name=f"{q.underlying} {q.expiry} {q.strike} {q.right}",
                native_currency=underlying.native_currency,
                source=q.source,
                retrieved_at=q.retrieved_at,
            )
            session.add(inst)
            session.flush()
            session.add(
                OptionContract(
                    instrument_id=inst.id,
                    underlying_instrument_id=underlying.id,
                    right=q.right,
                    strike=q.strike,
                    expiry=q.expiry,
                    style="American",
                    source=q.source,
                    retrieved_at=q.retrieved_at,
                )
            )
            existing_ids[q.occ_symbol] = inst.id
        session.flush()

        rows = [
            {
                "underlying_id": underlying.id,
                "snapshot_ts": snap_ts,
                "contract_id": existing_ids[q.occ_symbol],
                "bid": q.bid,
                "ask": q.ask,
                "last": q.last,
                "volume": q.volume,
                "open_interest": q.open_interest,
                "iv_vendor": q.implied_vol,
                "last_trade_time": q.last_trade_time,
                "currency": underlying.native_currency,
                "source": q.source,
                "retrieved_at": q.retrieved_at,
            }
            for q in quotes
            if q.occ_symbol in existing_ids
        ]
        if rows:
            session.execute(
                insert(OptionChainSnapshot)
                .values(rows)
                .on_conflict_do_nothing(constraint="uq_option_chain_key")
            )
            session.flush()

        # Ensure underlying has a spot price if none is stored yet.
        if _underlying_spot(session, underlying.id, _today()) is None:
            if quote_fetch is None:
                from platform_data.adapters.yahoo_quote import fetch_quote

                quote_fetch = fetch_quote
            uq = quote_fetch(underlying.display_symbol)
            if uq is not None and uq.last is not None and uq.last > 0:
                session.execute(
                    text(
                        "INSERT INTO market.quote_history "
                        "(instrument_id, quoted_at, last, bid, ask, "
                        "source, retrieved_at) "
                        "VALUES (:i, :qt, :l, NULL, NULL, :s, :r) "
                        "ON CONFLICT (instrument_id, quoted_at, source) DO NOTHING"
                    ),
                    {
                        "i": underlying.id,
                        "qt": uq.fetched_at,
                        "l": uq.last,
                        "s": "yahoo:yfinance",
                        "r": dt.datetime.now(dt.UTC),
                    },
                )
                session.flush()

        marked = mark_and_store_option(session, contract_id)
        session.commit()
        _failed_fetches.pop(contract_id, None)
        return marked is not None
    except Exception:  # noqa: BLE001 - best-effort on-demand fetch
        session.rollback()
        _failed_fetches[contract_id] = time.monotonic()
        return False
