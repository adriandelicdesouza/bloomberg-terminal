"""On-demand volatility surface fitting for option chain snapshots (#679).

When a ticker or expiry has a stored ``OptionChainSnapshot`` and ``PriceDaily`` close
but no ``VolSurface`` at that snapshot timestamp yet (e.g. loaded on demand or before
the nightly ``chain_snapshot`` run), ``ensure_surface_for_underlying`` fits and stores
the surface from the stored snapshot, spot, and ``UST_PAR`` yield curve.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
import time
from typing import Literal

from platform_data.records import OptionQuote
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.db.models_market import OptionChainSnapshot, VolSurface, YieldCurve
from app.api.db.models_ref import Instrument, OptionContract
from app.worker import chains

logger = logging.getLogger(__name__)

RETRY_AFTER_S = 600.0
_failed: dict[int, float] = {}


def ensure_surface_for_underlying(
    session: Session,
    underlying_id: int,
    *,
    as_of: dt.date | None = None,
) -> bool:
    """Fit and store ``VolSurface`` for ``underlying_id`` from its latest snapshot.

    Returns ``True`` if a new surface was fitted and committed, or ``False`` if one
    already exists at the latest snapshot timestamp, cooldown is active, required
    inputs are missing, or fitting fails. Never raises.
    """
    try:
        failed_at = _failed.get(underlying_id)
        if failed_at is not None and (time.monotonic() - failed_at) < RETRY_AFTER_S:
            return False

        day = as_of or dt.date.today()
        ts_stmt = select(func.max(OptionChainSnapshot.snapshot_ts)).where(
            OptionChainSnapshot.underlying_id == underlying_id
        )
        if as_of is not None:
            end = dt.datetime.combine(
                as_of + dt.timedelta(days=1), dt.time(), tzinfo=dt.UTC
            )
            ts_stmt = ts_stmt.where(OptionChainSnapshot.snapshot_ts < end)
        last_ts = session.scalar(ts_stmt)
        if last_ts is None:
            return False

        existing = session.scalar(
            select(VolSurface.id)
            .where(
                VolSurface.underlying_id == underlying_id,
                VolSurface.as_of_ts == last_ts,
            )
            .limit(1)
        )
        if existing is not None:
            return False

        underlying = session.get(Instrument, underlying_id)
        if underlying is None:
            _failed[underlying_id] = time.monotonic()
            return False

        spot = chains.latest_close(session, underlying_id, day)
        if spot is None:
            _failed[underlying_id] = time.monotonic()
            return False

        curve_date = session.scalar(
            select(func.max(YieldCurve.curve_date)).where(
                YieldCurve.curve_id == chains.CURVE_ID,
                YieldCurve.curve_date <= day,
            )
        )
        if curve_date is None:
            _failed[underlying_id] = time.monotonic()
            return False

        curve_rows = session.execute(
            select(YieldCurve.tenor_months, YieldCurve.rate).where(
                YieldCurve.curve_id == chains.CURVE_ID,
                YieldCurve.curve_date == curve_date,
            )
        ).all()
        curve = sorted((m / 12, math.log1p(float(r) / 100)) for m, r in curve_rows)
        if not curve:
            _failed[underlying_id] = time.monotonic()
            return False

        snap_rows = session.execute(
            select(OptionChainSnapshot, OptionContract)
            .join(
                OptionContract,
                OptionContract.instrument_id == OptionChainSnapshot.contract_id,
            )
            .where(
                OptionChainSnapshot.underlying_id == underlying_id,
                OptionChainSnapshot.snapshot_ts == last_ts,
                OptionContract.expiry >= day,
            )
            .order_by(
                OptionContract.expiry,
                OptionContract.strike,
                OptionContract.right,
            )
        ).all()
        if not snap_rows:
            _failed[underlying_id] = time.monotonic()
            return False

        by_expiry: dict[dt.date, list[OptionQuote]] = {}
        source = "yfinance"
        for snap, contract in snap_rows:
            source = snap.source
            right: Literal["C", "P"] = (
                "C" if str(contract.right).strip() == "C" else "P"
            )
            occ = (
                f"{underlying.display_symbol}{contract.expiry:%y%m%d}"
                f"{right}{int(contract.strike * 1000):08d}"
            )
            q = OptionQuote(
                source=snap.source,
                underlying=underlying.display_symbol,
                occ_symbol=occ,
                expiry=contract.expiry,
                strike=contract.strike,
                right=right,
                bid=snap.bid,
                ask=snap.ask,
                last=snap.last,
                volume=int(snap.volume) if snap.volume is not None else None,
                open_interest=int(snap.open_interest)
                if snap.open_interest is not None
                else None,
                implied_vol=snap.iv_vendor,
                last_trade_time=snap.last_trade_time,
                as_of=last_ts.date(),
                retrieved_at=snap.retrieved_at,
            )
            by_expiry.setdefault(contract.expiry, []).append(q)

        fits: list[chains.ExpiryFit] = []
        for expiry in sorted(by_expiry):
            years = (expiry - day).days / 365
            if years <= 0:
                continue
            try:
                fits.append(
                    chains.fit_expiry(
                        by_expiry[expiry],
                        spot[0],
                        years,
                        chains.rate_at(curve, years),
                        expiry,
                    )
                )
            except ValueError:
                continue

        if not fits:
            _failed[underlying_id] = time.monotonic()
            return False

        flags: list[chains.Flag] = []
        chains.build_surface(
            session,
            underlying_id,
            day,
            last_ts,
            fits,
            spot[0],
            source,
            flags,
            underlying.display_symbol,
        )
        session.commit()
        _failed.pop(underlying_id, None)
        return True
    except Exception:
        logger.exception(
            "on-demand surface fit failed for underlying_id=%s", underlying_id
        )
        try:
            session.rollback()
        except Exception:
            pass
        _failed[underlying_id] = time.monotonic()
        return False
