"""Options chain and pricing routes (#214).

Routes: ``GET /api/options/{id}/expiries``, ``GET /api/options/{id}/chain`` and
``POST /api/options/price``. Chains come from ``option_chain_snapshots``. Until an
option-chain source is approved (#74), a missing snapshot is reported as
unavailable with that reason. Every value is a ``Val`` (app/api/vals.py).

Maths is Python and Decimal at the boundary: the pricing and implied-vol solvers
come from ``options_platform`` (float internally, rounded back to Decimal), and
the quote rule is the spread limit of D34. The browser does no arithmetic.
"""

from __future__ import annotations

import datetime as dt
import math
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from options_platform.domain import ExerciseStyle, OptionType
from options_platform.pricing.binomial import crr_price
from options_platform.pricing.bsm import Greeks, bsm_greeks, bsm_price
from options_platform.pricing.implied_vol import solve_implied_vol
from options_platform.surface.arbitrage import (
    check_put_call_parity,
    check_vertical_monotonicity,
)
from options_platform.surface.deamericanise import escrowed_spot
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.db.models_market import (
    OptionChainSnapshot,
    PriceDaily,
    VolSurface,
    YieldCurve,
)
from app.api.db.models_ref import Instrument, OptionContract
from app.api.deps import DecimalStr, SessionDep, dec
from app.api.option_surface import ensure_surface_for_underlying
from app.api.slice_iv import nearest_slice, slice_iv
from app.api.vals import (
    Val,
    dec_str,
    latest_close,
    latest_surface_input,
    missing,
    ok,
    resolve_underlying,
)
from app.worker import ondemand

router = APIRouter(prefix="/api/options", tags=["options"])

NO_CHAIN_SOURCE = "No approved option-chain source (#74)"
SPREAD_LIMIT = Decimal("0.25")  # D34: MAX_RELATIVE_SPREAD
RATE_CURVE_ID = "UST_PAR"  # par yields in percent, stored by the chain job (#141)
TRADING_YEAR_DAYS = Decimal("365")
# A whole chain is priced per request (IV solve, model value and Greeks for every row),
# so the tree runs at 251 steps (about 16x faster than the 1001 default, with prices
# within about 0.2% of it). The same tree prices the IV, model and Greeks of a row.
CHAIN_TREE_STEPS = 251
# Upper vol bound for the IV solve. Deep in-the-money short-dated calls only reach their
# market price at high vols (an AAL $1 call, 7 days, needs about 11.5), so the bound
# is 20.0. Above that the price is not identified.
IV_HIGH = 20.0
MODEL_NOT_FITTED = "model needs a stored fitted surface slice for this expiry"

# P90 band: 90% two-sided interval is +/-1.645 sd of the lognormal.
P90_Z = 1.645
DEFAULT_SIGMA = 0.30
REALIZED_VOL_WINDOW = 61  # closes -> 60 returns
HISTORY_LIMIT = 200
CURVE_POINTS = 9

Side = Literal["both", "calls", "puts"]
Band = Literal["p90", "outside_p90", "all"]
Model = Literal["crr", "bs"]


# ---- response models (OpenAPI; they become the frontend types) ----


class ExpiryRow(BaseModel):
    date: str
    days: int
    listed: bool


class ExpiriesResponse(BaseModel):
    status: Literal["ok", "unavailable"]
    reason: str | None = None
    expiries: list[ExpiryRow]
    source: str | None = None
    as_of: str | None = None


class ChainRow(BaseModel):
    contract_id: int
    occ_symbol: str
    label: str
    bid: Val
    ask: Val
    mid: Val
    model: Val
    iv: Val
    gap: Val
    delta: Val
    gamma: Val
    theta: Val
    vega: Val
    quote_status: Val


class InputRow(BaseModel):
    label: str
    value: Val
    source: str | None = None
    as_of: str | None = None


class SummaryRow(BaseModel):
    label: str
    value: Val


class BandMeta(BaseModel):
    band: Band
    k_low: str | None = None
    k_high: str | None = None
    sigma_used: str | None = None
    sigma_source: str | None = None
    total_count: int
    filtered_count: int


class ChainResponse(BaseModel):
    status: Literal["ok", "unavailable"]
    reason: str | None = None
    rows: list[ChainRow]
    inputs: list[InputRow]
    summary: list[SummaryRow]
    as_of: str | None = None
    delayed: bool = True
    band_meta: BandMeta | None = None
    arbitrage: list[dict[str, Any]] = Field(default_factory=list)


class DisparityRow(BaseModel):
    contract_id: int
    symbol: str
    occ_symbol: str
    label: str
    expiry: str
    bid: Val
    ask: Val
    mid: Val
    model: Val
    gap: Val
    gap_pct: Val
    edge_over_spread: Val
    signal: Val
    actionable: bool


class DisparitiesResponse(BaseModel):
    status: Literal["ok", "unavailable"]
    reason: str | None = None
    rows: list[DisparityRow]
    as_of: str | None = None


class ContractInfo(BaseModel):
    contract_id: int
    underlying_id: int
    symbol: str
    strike: str
    right: str
    expiry: str
    exercise_style: str


class ContractQuote(BaseModel):
    bid: Val
    ask: Val
    mid: Val
    quote_status: Val
    as_of: str | None = None


class ContractAnalytics(BaseModel):
    iv: Val
    model_price: Val
    delta: Val
    gamma: Val
    theta: Val
    vega: Val
    rho: Val


class HistoryPoint(BaseModel):
    ts: str
    mid: str | None = None
    iv: str | None = None


class SpotPoint(BaseModel):
    spot: str
    price: str
    delta: str
    gamma: str


class VolPoint(BaseModel):
    vol: str
    price: str
    vega: str


class DaysPoint(BaseModel):
    days: int
    price: str
    theta: str


class VarianceCurves(BaseModel):
    vs_spot: list[SpotPoint] = []
    vs_vol: list[VolPoint] = []
    vs_days: list[DaysPoint] = []


class ContractDetailResponse(BaseModel):
    status: Literal["ok", "unavailable"]
    reason: str | None = None
    contract: ContractInfo | None = None
    quote: ContractQuote | None = None
    analytics: ContractAnalytics | None = None
    history: list[HistoryPoint] = []
    variance_curves: VarianceCurves = VarianceCurves()


class PriceResponse(BaseModel):
    status: Literal["ok", "unavailable"]
    price: Val
    delta: Val
    gamma: Val
    theta: Val
    vega: Val
    rho: Val


class DividendIn(BaseModel):
    days: int = Field(ge=0, description="calendar days from today to the ex-date")
    amount: DecimalStr = Field(description="cash amount per share as a decimal string")


class PriceIn(BaseModel):
    type: Literal["call", "put"]
    model: Model = "bs"
    spot: DecimalStr
    strike: DecimalStr
    days: int = Field(ge=1)
    vol: DecimalStr
    rate: DecimalStr
    dividends: list[DividendIn] | None = None
    div_yield: DecimalStr | None = None

    @model_validator(mode="after")
    def _one_dividend_form(self) -> PriceIn:
        if self.dividends is not None and self.div_yield is not None:
            raise ValueError("give either dividends or div_yield, not both")
        return self


# ---- helpers ----


def _label(strike: Decimal, right: str) -> str:
    return f"{format(strike.normalize(), 'f')}{right}"


def _pct(value: Decimal) -> str:
    return f"{(value * 100).quantize(Decimal('0.1'))}%"


def quote_reason(
    bid: Decimal | None, ask: Decimal | None
) -> tuple[Decimal | None, str | None]:
    """(mid, rejection reason). The spread limit is D34 (0.25 of mid)."""
    if bid is None or ask is None:
        return None, "no two-sided quote"
    if bid < 0 or ask <= 0 or ask < bid:
        return None, "crossed or empty quote"
    mid = (bid + ask) / 2
    if mid <= 0:
        return None, "zero mid"
    rel = (ask - bid) / mid
    if rel > SPREAD_LIMIT:
        return (
            mid,
            f"spread {_pct(rel)} of mid above the {_pct(SPREAD_LIMIT)} limit (D34)",
        )
    return mid, None


def _rate_for(session: Session, days: int) -> tuple[Decimal, dt.date, str] | None:
    """Latest stored rate point nearest the expiry (no interpolation)."""
    day = session.scalar(
        select(func.max(YieldCurve.curve_date)).where(
            YieldCurve.curve_id == RATE_CURVE_ID
        )
    )
    if day is None:
        return None
    rows = session.scalars(
        select(YieldCurve).where(
            YieldCurve.curve_id == RATE_CURVE_ID, YieldCurve.curve_date == day
        )
    ).all()
    if not rows:
        return None
    target = Decimal(days) / Decimal("30.4375")
    best = min(
        rows, key=lambda r: (abs(Decimal(r.tenor_months) - target), r.tenor_months)
    )
    return best.rate, day, best.source


def _greeks_per_unit(g: Any) -> dict[str, str]:
    """Theta per calendar day and vega per one vol point (1%), the page's units."""
    return {
        "delta": dec_str(g.delta),
        "gamma": dec_str(g.gamma),
        "theta": dec_str(g.theta / 365.0),
        "vega": dec_str(g.vega / 100.0),
    }


def _implied_vol(
    price: Decimal,
    spot: float,
    strike: float,
    t: float,
    rate: float,
    q: float,
    right: OptionType,
    style: str,
    model: str,
) -> float:
    """Implied vol for a quote. American contracts under the CRR model use the tree."""
    if model == "crr" and style == "American":

        def pricer(v: float) -> float:
            return crr_price(
                spot,
                strike,
                t,
                rate,
                v,
                right,
                ExerciseStyle.AMERICAN,
                q,
                CHAIN_TREE_STEPS,
            )
    else:

        def pricer(v: float) -> float:
            return bsm_price(spot, strike, t, rate, v, right, q)

    return solve_implied_vol(float(price), pricer, high=IV_HIGH)


def _crr_greeks(
    spot: float,
    strike: float,
    t: float,
    rate: float,
    vol: float,
    right: OptionType,
    q: float,
) -> Greeks:
    """Greeks of an American option by central differences of the CRR tree.

    Bumps: 1% of spot (or three tree nodes, if wider) for delta and gamma, 1 vol
    point for vega, one calendar day for theta (reported per year like the BSM Greeks;
    the caller divides). Rho is a central difference over a 1 point rate bump, per unit.
    """

    def price(s: float = spot, v: float = vol, tt: float = t, r: float = rate) -> float:
        return crr_price(
            s, strike, tt, r, v, right, ExerciseStyle.AMERICAN, q, CHAIN_TREE_STEPS
        )

    # The tree price is piecewise linear in spot between nodes, so the bump must span
    # several node spacings or gamma reads as zero.
    h = max(spot * 0.01, 3 * spot * vol * math.sqrt(t / CHAIN_TREE_STEPS))
    up, mid, down = price(spot + h), price(), price(spot - h)
    dv = 0.01
    dt_ = min(1 / 365, t / 2)
    return Greeks(
        delta=(up - down) / (2 * h),
        gamma=(up - 2 * mid + down) / (h * h),
        theta=(price(tt=t - dt_) - mid) / dt_,
        vega=(price(v=vol + dv) - price(v=max(vol - dv, 1e-4)))
        / (dv + min(dv, vol - 1e-4)),
        rho=(price(r=rate + 0.01) - price(r=rate - 0.01)) / 0.02,
    )


def _model_price(
    spot: float,
    strike: float,
    t: float,
    rate: float,
    vol: float,
    q: float,
    right: OptionType,
    style: str,
    model: str,
) -> float:
    """Price at ``vol`` with the same pricer the IV solve uses."""
    if model == "crr" and style == "American":
        return crr_price(
            spot,
            strike,
            t,
            rate,
            vol,
            right,
            ExerciseStyle.AMERICAN,
            q,
            CHAIN_TREE_STEPS,
        )
    return bsm_price(spot, strike, t, rate, vol, right, q)


def _realized_vol(session: Session, instrument_id: int, today: dt.date) -> float | None:
    """Annualised stdev of daily log returns of the stored closes, or None."""
    closes = session.scalars(
        select(PriceDaily.close)
        .where(
            PriceDaily.instrument_id == instrument_id, PriceDaily.trade_date <= today
        )
        .order_by(PriceDaily.trade_date.desc())
        .limit(REALIZED_VOL_WINDOW)
    ).all()
    px = [float(c) for c in reversed(closes) if c is not None and c > 0]
    if len(px) < 3:
        return None
    rets = [math.log(b / a) for a, b in zip(px, px[1:], strict=False)]
    mean = sum(rets) / len(rets)
    var = sum((x - mean) ** 2 for x in rets) / (len(rets) - 1)
    vol = math.sqrt(var * 252)
    return vol if vol > 0 else None


def p90_bounds(spot: float, rate: float, sigma: float, t: float) -> tuple[float, float]:
    """K_low, K_high = S exp((r - sigma^2/2) T -/+ 1.645 sigma sqrt(T))."""
    drift = (rate - 0.5 * sigma * sigma) * t
    spread = P90_Z * sigma * math.sqrt(t)
    return spot * math.exp(drift - spread), spot * math.exp(drift + spread)


def _band_sigma(
    session: Session,
    underlying_id: int,
    fit_slice: dict | None,
    t: float,
    today: dt.date,
) -> tuple[float, str]:
    """ATM sigma: stored VolSurface slice, else realized vol, else the default."""
    if fit_slice is not None:
        atm = slice_iv(fit_slice, 0.0, t)
        if atm is not None and atm > 0:
            return atm, "VolSurface ATM"
    rv = _realized_vol(session, underlying_id, today)
    if rv is not None:
        return rv, "realized vol (stored closes)"
    return DEFAULT_SIGMA, f"default {DEFAULT_SIGMA:.2f}"


def _chain_unavailable(
    reason: str,
    as_of: dt.datetime | None = None,
    band_meta: dict | None = None,
) -> dict:
    return {
        "band_meta": band_meta,
        "status": "unavailable",
        "reason": reason,
        "rows": [],
        "inputs": [],
        "summary": [],
        "as_of": as_of.isoformat() if as_of else None,
        "delayed": True,
        "arbitrage": [],
    }


# ---- routes ----


def _disparities_for_underlying(
    session: Session,
    u: Any,
    *,
    today: dt.date,
    model: Model = "crr",
) -> tuple[list[tuple[bool, Decimal, dict]], dt.datetime | None, str | None]:
    """Score non-expired contracts at the latest snapshot against VolSurface."""
    last_ts = session.scalar(
        select(func.max(OptionChainSnapshot.snapshot_ts)).where(
            OptionChainSnapshot.underlying_id == u.id
        )
    )
    if last_ts is None:
        return [], None, "no chain snapshot stored yet"
    fitted = session.scalar(
        select(VolSurface)
        .where(VolSurface.underlying_id == u.id)
        .order_by(VolSurface.as_of_ts.desc())
        .limit(1)
    )
    if fitted is None:
        return [], last_ts, "no fitted vol surface stored yet"

    pairs = session.execute(
        select(OptionChainSnapshot, OptionContract, Instrument.display_symbol)
        .join(
            OptionContract,
            OptionContract.instrument_id == OptionChainSnapshot.contract_id,
        )
        .join(Instrument, Instrument.id == OptionContract.instrument_id)
        .where(
            OptionChainSnapshot.underlying_id == u.id,
            OptionChainSnapshot.snapshot_ts == last_ts,
            OptionContract.expiry > today,
        )
        .order_by(OptionContract.expiry, OptionContract.strike, OptionContract.right)
    ).all()
    if not pairs:
        return [], last_ts, None

    spot_row = latest_close(session, u.id, today)
    slices = (fitted.params or {}).get("slices") or []
    expiry_ctx: dict[
        dt.date, tuple[float, float, float, float, dict, float] | None
    ] = {}
    scored: list[tuple[bool, Decimal, dict]] = []

    for snap, c, occ_symbol in pairs:
        if c.expiry not in expiry_ctx:
            days = (c.expiry - today).days
            if days <= 0:
                expiry_ctx[c.expiry] = None
            else:
                t_float = days / 365
                rate = _rate_for(session, days)
                r_cont = math.log1p(float(rate[0]) / 100) if rate else None
                surf = latest_surface_input(session, u.id, c.expiry)
                spot_px = (
                    float(surf.forward) * math.exp(-r_cont * t_float)
                    if r_cont is not None and surf is not None
                    else (float(spot_row.close) if spot_row is not None else None)
                )
                q_cont = (
                    0.0
                    if r_cont is not None and (surf is not None or spot_row is not None)
                    else None
                )
                fit_slice = nearest_slice(slices, t_float)
                if (
                    fit_slice is None
                    or spot_px is None
                    or r_cont is None
                    or q_cont is None
                ):
                    expiry_ctx[c.expiry] = None
                else:
                    forward_px = (
                        float(surf.forward)
                        if surf is not None
                        else spot_px * math.exp(r_cont * t_float)
                    )
                    expiry_ctx[c.expiry] = (
                        t_float,
                        spot_px,
                        r_cont,
                        q_cont,
                        fit_slice,
                        forward_px,
                    )
        ctx = expiry_ctx[c.expiry]
        if ctx is None:
            continue
        t_float, spot_px, r_cont, q_cont, fit_slice, forward_px = ctx
        mid, _reject = quote_reason(snap.bid, snap.ask)
        if mid is None:
            continue
        mv = slice_iv(
            fit_slice,
            math.log(float(c.strike) / forward_px),
            t_float,
        )
        if mv is None:
            continue
        right = OptionType.CALL if c.right == "C" else OptionType.PUT
        mp = _model_price(
            spot_px,
            float(c.strike),
            t_float,
            r_cont,
            mv,
            q_cont,
            right,
            c.style,
            model,
        )
        model_dec = Decimal(dec_str(mp))
        gap = mid - model_dec
        src = snap.source
        as_of_str = last_ts.isoformat()
        gap_pct_val = (
            ok(
                dec_str(gap / model_dec * Decimal("100")),
                "derived: gap / model * 100",
                last_ts,
            )
            if model_dec > 0
            else missing("model price is zero", src, as_of_str)
        )
        half_spread = (
            (snap.ask - snap.bid) / 2
            if snap.bid is not None and snap.ask is not None
            else None
        )
        edge_val = (
            ok(
                dec_str(abs(gap) / half_spread),
                "derived: |gap| / half_spread",
                last_ts,
            )
            if half_spread is not None and half_spread > 0
            else missing("needs positive bid-ask spread", src, as_of_str)
        )
        signal_str = "CHEAP" if mid < model_dec else "RICH"
        actionable = (
            signal_str == "CHEAP" and snap.ask is not None and snap.ask < model_dec
        ) or (signal_str == "RICH" and snap.bid is not None and snap.bid > model_dec)

        row = {
            "contract_id": c.instrument_id,
            "symbol": u.display_symbol,
            "occ_symbol": occ_symbol,
            "label": f"{_label(c.strike, c.right)} {c.expiry.strftime('%m/%d')}",
            "expiry": c.expiry.isoformat(),
            "bid": ok(snap.bid, src, last_ts)
            if snap.bid is not None
            else missing("no bid stored", src, as_of_str),
            "ask": ok(snap.ask, src, last_ts)
            if snap.ask is not None
            else missing("no ask stored", src, as_of_str),
            "mid": ok(mid, src, last_ts),
            "model": ok(
                dec_str(mp), f"derived from {fitted.source} (fitted slice)", last_ts
            ),
            "gap": ok(dec_str(gap), "derived: mid minus model", last_ts),
            "gap_pct": gap_pct_val,
            "edge_over_spread": edge_val,
            "signal": ok(signal_str, "derived: mid vs model", last_ts),
            "actionable": actionable,
        }
        scored.append((actionable, abs(gap), row))

    return scored, last_ts, None


@router.get("/disparities", response_model=DisparitiesResponse)
def disparities(
    session: SessionDep,
    limit: int = 50,
    model: Model = "crr",
) -> dict:
    """Rank price disparities across active equities/ETFs with surfaces & chains."""
    today = dt.date.today()
    underlyings = session.scalars(
        select(Instrument)
        .where(
            Instrument.is_active.is_(True),
            Instrument.kind.in_(("equity", "etf")),
            Instrument.id.in_(select(VolSurface.underlying_id).distinct()),
            Instrument.id.in_(select(OptionChainSnapshot.underlying_id).distinct()),
        )
        .order_by(Instrument.display_symbol)
    ).all()
    if not underlyings:
        return {
            "status": "unavailable",
            "reason": (
                "no active equities or ETFs with stored surface and chain snapshot"
            ),
            "rows": [],
            "as_of": None,
        }
    all_scored: list[tuple[bool, Decimal, dict]] = []
    latest_ts: dt.datetime | None = None
    for u in underlyings:
        scored, last_ts, _reason = _disparities_for_underlying(
            session, u, today=today, model=model
        )
        all_scored.extend(scored)
        if last_ts is not None and (latest_ts is None or last_ts > latest_ts):
            latest_ts = last_ts
    all_scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    cap = max(1, min(limit, 500))
    return {
        "status": "ok",
        "reason": None,
        "rows": [row for _, _, row in all_scored[:cap]],
        "as_of": latest_ts.isoformat() if latest_ts else None,
    }


@router.get("/{id}/disparities", response_model=DisparitiesResponse)
def underlying_disparities(
    id: str,
    session: SessionDep,
    limit: int = 50,
    model: Model = "crr",
) -> dict:
    """Rank cross-expiry price disparities for one underlying security."""
    u = resolve_underlying(session, id)
    if u is None:
        return {
            "status": "unavailable",
            "reason": f"unknown security {id}",
            "rows": [],
            "as_of": None,
        }
    today = dt.date.today()
    scored, last_ts, reason = _disparities_for_underlying(
        session, u, today=today, model=model
    )
    if reason is not None:
        return {
            "status": "unavailable",
            "reason": reason,
            "rows": [],
            "as_of": last_ts.isoformat() if last_ts else None,
        }
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    cap = max(1, min(limit, 500))
    return {
        "status": "ok",
        "reason": None,
        "rows": [row for _, _, row in scored[:cap]],
        "as_of": last_ts.isoformat() if last_ts else None,
    }


@router.get("/{id}/expiries", response_model=ExpiriesResponse)
def expiries(id: str, session: SessionDep) -> dict:
    """Listed (not yet expired) option expiries stored for a security."""
    u = resolve_underlying(session, id)
    if u is None:
        return {
            "status": "unavailable",
            "reason": f"unknown security {id}",
            "expiries": [],
            "source": None,
            "as_of": None,
        }
    # Load this company's option chain now if a search just created it.
    loaded = ondemand.ensure("chain", u.id)
    today = dt.date.today()
    # Only expiries in the newest chain snapshot, the one the chain serves. An expiry
    # outside it opens as "no chain snapshot stored". The snapshot job skips
    # expiries under CHAIN_MIN_DAYS, so a 5-day AAPL expiry was listed but unavailable.
    last_ts = session.scalar(
        select(func.max(OptionChainSnapshot.snapshot_ts)).where(
            OptionChainSnapshot.underlying_id == u.id
        )
    )
    if last_ts is None:
        return {
            "status": "unavailable",
            "reason": loaded.reason or "no chain snapshot stored yet",
            "expiries": [],
            "source": None,
            "as_of": None,
        }
    rows = session.execute(
        select(
            OptionContract.expiry, OptionContract.source, OptionContract.retrieved_at
        )
        .join(
            OptionChainSnapshot,
            OptionChainSnapshot.contract_id == OptionContract.instrument_id,
        )
        .where(
            OptionChainSnapshot.underlying_id == u.id,
            OptionChainSnapshot.snapshot_ts == last_ts,
            OptionContract.expiry >= today,
        )
        .order_by(OptionContract.expiry)
    ).all()
    if not rows:
        return {
            "status": "unavailable",
            "reason": f"No listed options stored for {u.display_symbol}",
            "expiries": [],
            "source": None,
            "as_of": None,
        }
    dates = sorted({r.expiry for r in rows})
    newest = max(rows, key=lambda r: r.retrieved_at)
    return {
        "status": "ok",
        "expiries": [
            {"date": d.isoformat(), "days": (d - today).days, "listed": True}
            for d in dates
        ],
        "source": newest.source,
        "as_of": newest.retrieved_at.date().isoformat(),
    }


@router.get("/{id}/chain", response_model=ChainResponse)
def chain(
    id: str,
    session: SessionDep,
    expiry: dt.date,
    side: Side = "both",
    model: Model = "crr",
    band: Band = "p90",
    min_strike: DecimalStr | None = None,
    max_strike: DecimalStr | None = None,
) -> dict:
    """Model vs market rows for one expiry from the newest stored snapshot.

    ``band`` limits the strikes before any pricing: ``p90`` keeps strikes inside the
    90% lognormal interval, ``outside_p90`` the rest, ``all`` keeps every strike.
    ``min_strike`` and ``max_strike`` further bound the strike in any band.
    """
    u = resolve_underlying(session, id)
    if u is None:
        return _chain_unavailable(f"unknown security {id}")
    uid = u.id
    loaded = ondemand.ensure("chain", uid)
    today = dt.date.today()
    days = (expiry - today).days
    if days <= 0:
        return _chain_unavailable(f"expiry {expiry.isoformat()} is not in the future")
    last_ts = session.scalar(
        select(func.max(OptionChainSnapshot.snapshot_ts)).where(
            OptionChainSnapshot.underlying_id == uid
        )
    )
    if last_ts is None:
        return _chain_unavailable(
            loaded.reason or f"{NO_CHAIN_SOURCE}: no chain snapshot stored yet"
        )
    surf = latest_surface_input(session, uid, expiry)
    fitted = session.scalar(
        select(VolSurface)
        .where(VolSurface.underlying_id == uid)
        .order_by(VolSurface.as_of_ts.desc())
        .limit(1)
    )
    if fitted is None or (surf is None and fitted.as_of_ts < last_ts):
        if ensure_surface_for_underlying(session, uid):
            surf = latest_surface_input(session, uid, expiry)
            fitted = session.scalar(
                select(VolSurface)
                .where(VolSurface.underlying_id == uid)
                .order_by(VolSurface.as_of_ts.desc())
                .limit(1)
            )
    # Inputs. Each one is a Val; an absent input is unavailable, never zero.
    spot_row = latest_close(session, uid, today)
    spot_val = (
        ok(spot_row.close, spot_row.source, spot_row.trade_date)
        if spot_row
        else missing("no stored close for the underlying")
    )
    rate = _rate_for(session, days)
    # The curve is stored in percent par yield; pricing uses the continuous rate.
    r_cont = math.log1p(float(rate[0]) / 100) if rate else None
    rate_val = (
        ok(dec_str(r_cont), rate[2], rate[1])
        if rate and r_cont is not None
        else missing(f"no stored {RATE_CURVE_ID} rate curve")
    )
    t_float = days / 365
    # The stored close is older than the chain quotes, so pricing prefers a spot
    # aligned to the parity forward (S = F e^(-rT)) and zero carry, as the
    # chain job does, falling back to the stored close when no forward is stored yet.
    q_cont = (
        0.0
        if r_cont is not None and (surf is not None or spot_row is not None)
        else None
    )
    spot_px = (
        float(surf.forward) * math.exp(-r_cont * t_float)
        if r_cont is not None and surf is not None
        else (float(spot_row.close) if spot_row is not None else None)
    )
    fit_slice = (
        nearest_slice((fitted.params or {}).get("slices") or [], t_float)
        if fitted is not None
        else None
    )
    fwd_val = (
        ok(surf.forward, surf.source, surf.retrieved_at.date())
        if surf
        else missing("no stored forward (#106)")
    )
    div_val = (
        ok(dec_str(q_cont), surf.source, surf.retrieved_at.date())
        if surf is not None and q_cont is not None
        else missing("no stored dividend yield (#105)")
    )
    inputs = [
        {
            "label": "Spot (stored close)",
            "value": spot_val,
            "source": spot_row.source if spot_row else None,
            "as_of": spot_row.trade_date.isoformat() if spot_row else None,
        },
        {
            "label": "Spot (parity-aligned)",
            "value": ok(dec_str(spot_px), surf.source, surf.retrieved_at.date())
            if spot_px is not None and surf is not None
            else missing("needs a stored forward and rate curve"),
            "source": surf.source if surf else None,
            "as_of": None,
        },
        {
            "label": "Forward (parity)",
            "value": fwd_val,
            "source": surf.source if surf else None,
            "as_of": None,
        },
        {
            "label": "Rate (curve to expiry)",
            "value": rate_val,
            "source": rate[2] if rate else None,
            "as_of": rate[1].isoformat() if rate else None,
        },
        {
            "label": "Dividends (yield, to expiry)",
            "value": div_val,
            "source": surf.source if surf else None,
            "as_of": None,
        },
        {
            "label": "Days",
            "value": ok(days, "calendar days from today", today),
            "source": None,
            "as_of": today.isoformat(),
        },
        {
            "label": "Model",
            "value": ok(
                f"{model.upper()} on stored {fitted.model} fit",
                fitted.source,
                fitted.as_of_ts.date(),
            )
            if fitted is not None and fit_slice is not None
            else missing(MODEL_NOT_FITTED),
            "source": fitted.source if fitted is not None else None,
            "as_of": fitted.as_of_ts.date().isoformat() if fitted else None,
        },
    ]

    # Strike filtering happens in SQL, before the IV solve and the CRR tree.
    base = (
        select(OptionChainSnapshot, OptionContract, Instrument.display_symbol)
        .join(
            OptionContract,
            OptionContract.instrument_id == OptionChainSnapshot.contract_id,
        )
        .join(Instrument, Instrument.id == OptionContract.instrument_id)
        .where(
            OptionChainSnapshot.underlying_id == u.id,
            OptionChainSnapshot.snapshot_ts == last_ts,
            OptionContract.expiry == expiry,
        )
    )
    if side != "both":
        base = base.where(OptionContract.right == ("C" if side == "calls" else "P"))
    total_count = session.scalar(select(func.count()).select_from(base.subquery())) or 0
    if total_count == 0:
        return _chain_unavailable(
            f"no chain snapshot stored for {expiry.isoformat()}", last_ts
        )
    k_low: Decimal | None = None
    k_high: Decimal | None = None
    sigma_used, sigma_source = _band_sigma(session, u.id, fit_slice, t_float, today)
    s_ref = (
        spot_px
        if spot_px is not None
        else (float(spot_row.close) if spot_row else None)
    )
    stmt = base
    if band != "all" and s_ref is not None:
        lo, hi = p90_bounds(s_ref, r_cont or 0.0, sigma_used, t_float)
        k_low, k_high = Decimal(dec_str(lo)), Decimal(dec_str(hi))
        if band == "p90":
            stmt = stmt.where(OptionContract.strike.between(k_low, k_high))
        else:
            stmt = stmt.where(
                (OptionContract.strike < k_low) | (OptionContract.strike > k_high)
            )
    if min_strike is not None:
        stmt = stmt.where(OptionContract.strike >= dec(min_strike))
    if max_strike is not None:
        stmt = stmt.where(OptionContract.strike <= dec(max_strike))
    pairs = session.execute(
        stmt.order_by(OptionContract.strike, OptionContract.right)
    ).all()
    band_meta = {
        "band": band,
        "k_low": dec_str(k_low) if k_low is not None else None,
        "k_high": dec_str(k_high) if k_high is not None else None,
        "sigma_used": dec_str(sigma_used),
        "sigma_source": sigma_source,
        "total_count": total_count,
        "filtered_count": len(pairs),
    }
    if not pairs:
        return _chain_unavailable(
            f"no contracts in the {band} strike band for {expiry.isoformat()}",
            last_ts,
            band_meta,
        )

    t_years = Decimal(days) / TRADING_YEAR_DAYS
    rows: list[dict] = []
    gaps_call: list[Decimal] = []
    gaps_put: list[Decimal] = []
    call_mids: dict[float, float] = {}
    put_mids: dict[float, float] = {}
    rejected = 0
    priced = 0
    for snap, c, occ_symbol in pairs:
        src = snap.source
        as_of = last_ts.isoformat()
        mid, reject = quote_reason(snap.bid, snap.ask)
        if reject:
            rejected += 1
        elif mid is not None:
            if c.right == "C":
                call_mids[float(c.strike)] = float(mid)
            else:
                put_mids[float(c.strike)] = float(mid)
        quote_status = ok(f"rejected: {reject}" if reject else "ok", src, last_ts)
        iv_val: dict
        greeks: dict[str, dict]
        if reject or mid is None:
            iv_val = missing(
                f"not identified: quote {reject or 'has no mid'}", src, as_of
            )
            greeks = {
                k: missing("needs an identified IV", src, as_of)
                for k in ("delta", "gamma", "theta", "vega")
            }
        elif spot_px is None or r_cont is None or q_cont is None:
            missing_input = (
                "spot"
                if spot_px is None
                else "rate curve"
                if r_cont is None
                else "forward"
            )
            iv_val = missing(f"IV needs a stored {missing_input}", src, as_of)
            greeks = {
                k: missing(f"IV needs a stored {missing_input}", src, as_of)
                for k in ("delta", "gamma", "theta", "vega")
            }
        else:
            right = OptionType.CALL if c.right == "C" else OptionType.PUT
            try:
                iv = _implied_vol(
                    mid,
                    spot_px,
                    float(c.strike),
                    float(t_years),
                    r_cont,
                    q_cont,
                    right,
                    c.style,
                    model,
                )
            except ValueError as exc:
                iv_val = missing(f"not identified: {exc}", src, as_of)
                greeks = {
                    k: missing("needs an identified IV", src, as_of)
                    for k in ("delta", "gamma", "theta", "vega")
                }
            else:
                iv_val = ok(dec_str(iv), f"derived from {src} (IV solve)", last_ts)
                if c.style == "American" and model == "crr":
                    g = _crr_greeks(
                        spot_px,
                        float(c.strike),
                        float(t_years),
                        r_cont,
                        iv,
                        right,
                        q_cont,
                    )
                    per = _greeks_per_unit(g)
                    greeks = {
                        k: ok(v, f"derived from {src} (CRR, bumped)", last_ts)
                        for k, v in per.items()
                    }
                else:
                    g = bsm_greeks(
                        spot_px,
                        float(c.strike),
                        float(t_years),
                        r_cont,
                        iv,
                        right,
                        q_cont,
                    )
                    per = _greeks_per_unit(g)
                    greeks = {
                        k: ok(v, f"derived from {src} (BSM)", last_ts)
                        for k, v in per.items()
                    }
        model_val = missing(MODEL_NOT_FITTED, src, as_of)
        gap_val = missing("needs a model value", src, as_of)
        if (
            fit_slice is not None
            and fitted is not None
            and spot_px is not None
            and r_cont is not None
            and q_cont is not None
        ):
            forward_px = (
                float(surf.forward)
                if surf is not None
                else spot_px * math.exp(r_cont * t_float)
            )
            mv = slice_iv(
                fit_slice,
                math.log(float(c.strike) / forward_px),
                t_float,
            )
            if mv is None:
                model_val = missing(
                    "strike outside the fitted slice's quoted range", src, as_of
                )
            else:
                right = OptionType.CALL if c.right == "C" else OptionType.PUT
                mp = _model_price(
                    spot_px,
                    float(c.strike),
                    t_float,
                    r_cont,
                    mv,
                    q_cont,
                    right,
                    c.style,
                    model,
                )
                model_val = ok(
                    dec_str(mp), f"derived from {fitted.source} (fitted slice)", last_ts
                )
                if reject:
                    if c.style == "American" and model == "crr":
                        mg = _crr_greeks(
                            spot_px,
                            float(c.strike),
                            float(t_years),
                            r_cont,
                            mv,
                            right,
                            q_cont,
                        )
                        mper = _greeks_per_unit(mg)
                        greeks = {
                            k: ok(
                                v, f"derived from {fitted.source} (model CRR)", last_ts
                            )
                            for k, v in mper.items()
                        }
                    else:
                        mg = bsm_greeks(
                            spot_px,
                            float(c.strike),
                            float(t_years),
                            r_cont,
                            mv,
                            right,
                            q_cont,
                        )
                        mper = _greeks_per_unit(mg)
                        greeks = {
                            k: ok(
                                v, f"derived from {fitted.source} (model BSM)", last_ts
                            )
                            for k, v in mper.items()
                        }
                if mid is not None:
                    gap = mid - Decimal(dec_str(mp))
                    gap_src = (
                        "derived: mid minus model"
                        if not reject
                        else "derived: mid minus model (wide quote)"
                    )
                    gap_val = ok(dec_str(gap), gap_src, last_ts)
                    if not reject:
                        (gaps_call if c.right == "C" else gaps_put).append(gap)
                        priced += 1
        rows.append(
            {
                "contract_id": c.instrument_id,
                "occ_symbol": occ_symbol,
                "label": _label(c.strike, c.right),
                "bid": ok(snap.bid, src, last_ts)
                if snap.bid is not None
                else missing("no bid stored", src, as_of),
                "ask": ok(snap.ask, src, last_ts)
                if snap.ask is not None
                else missing("no ask stored", src, as_of),
                "mid": ok(mid, src, last_ts)
                if mid is not None
                else missing("no two-sided quote", src, as_of),
                "model": model_val,
                "iv": iv_val,
                "gap": gap_val,
                "delta": greeks["delta"],
                "gamma": greeks["gamma"],
                "theta": greeks["theta"],
                "vega": greeks["vega"],
                "quote_status": quote_status,
            }
        )
    vertical_flags = check_vertical_monotonicity(
        sorted(call_mids.items()), "C"
    ) + check_vertical_monotonicity(sorted(put_mids.items()), "P")
    chain_forward_px = (
        float(surf.forward)
        if surf is not None
        else (
            spot_px * math.exp(r_cont * t_float)
            if spot_px is not None and r_cont is not None
            else None
        )
    )
    common_strikes = sorted(set(call_mids) & set(put_mids))
    parity_pairs = [(k, call_mids[k], put_mids[k]) for k in common_strikes]
    if chain_forward_px is not None and r_cont is not None and parity_pairs:
        df = math.exp(-r_cont * t_float)
        parity_flags = check_put_call_parity(parity_pairs, chain_forward_px, df)
        parity_count: int | None = len(parity_flags)
    else:
        parity_flags = []
        parity_count = None
    arbitrage: list[dict[str, Any]] = [
        {
            "type": "put_call_parity",
            "strike": f.strike,
            "call_mid": f.call_mid,
            "put_mid": f.put_mid,
            "residual": f.residual,
            "implied_forward": f.implied_forward,
        }
        for f in parity_flags
    ] + [
        {
            "type": "vertical_monotonicity",
            "right": f.right,
            "low_strike": f.low_strike,
            "high_strike": f.high_strike,
            "low_mid": f.low_mid,
            "high_mid": f.high_mid,
            "violation": f.violation,
        }
        for f in vertical_flags
    ]
    summary = _summary(
        priced,
        rejected,
        gaps_call,
        gaps_put,
        parity_count=parity_count,
        vertical_count=len(vertical_flags),
        last_ts=last_ts,
    )
    return {
        "status": "ok",
        "reason": None,
        "rows": rows,
        "inputs": inputs,
        "summary": summary,
        "as_of": last_ts.isoformat(),
        "delayed": True,
        "band_meta": band_meta,
        "arbitrage": arbitrage,
    }


def _greeks_at(
    spot: float,
    strike: float,
    t: float,
    rate: float,
    vol: float,
    q: float,
    right: OptionType,
    style: str,
    model: str,
) -> Greeks:
    if model == "crr" and style == "American":
        return _crr_greeks(spot, strike, t, rate, vol, right, q)
    return bsm_greeks(spot, strike, t, rate, vol, right, q)


def _contract_unavailable(reason: str, contract: dict | None = None) -> dict:
    return {
        "status": "unavailable",
        "reason": reason,
        "contract": contract,
        "quote": None,
        "analytics": None,
        "history": [],
        "variance_curves": {"vs_spot": [], "vs_vol": [], "vs_days": []},
    }


def _curves(
    spot: float,
    strike: float,
    t: float,
    rate: float,
    vol: float,
    q: float,
    right: OptionType,
    style: str,
    model: str,
    days: int,
) -> dict:
    """Price and one Greek over spot, vol and days, all by the page's pricer."""
    n = CURVE_POINTS

    def px(s_: float, v_: float, t_: float) -> float:
        return _model_price(s_, strike, t_, rate, v_, q, right, style, model)

    vs_spot, vs_vol, vs_days = [], [], []
    for i in range(n):
        s_ = spot * (0.8 + 0.4 * i / (n - 1))
        g = _greeks_at(s_, strike, t, rate, vol, q, right, style, model)
        vs_spot.append(
            {
                "spot": dec_str(s_),
                "price": dec_str(px(s_, vol, t)),
                "delta": dec_str(g.delta),
                "gamma": dec_str(g.gamma),
            }
        )
        v_ = max(vol * (0.5 + i / (n - 1)), 1e-3)
        g = _greeks_at(spot, strike, t, rate, v_, q, right, style, model)
        vs_vol.append(
            {
                "vol": dec_str(v_),
                "price": dec_str(px(spot, v_, t)),
                "vega": dec_str(g.vega / 100.0),
            }
        )
    for d in sorted({max(1, round(days * (i + 1) / n)) for i in range(n)}):
        t_ = d / 365
        g = _greeks_at(spot, strike, t_, rate, vol, q, right, style, model)
        vs_days.append(
            {
                "days": d,
                "price": dec_str(px(spot, vol, t_)),
                "theta": dec_str(g.theta / 365.0),
            }
        )
    return {"vs_spot": vs_spot, "vs_vol": vs_vol, "vs_days": vs_days}


@router.get("/contract/{contract_id}", response_model=ContractDetailResponse)
def contract_detail(
    contract_id: int, session: SessionDep, model: Model = "crr"
) -> dict:
    """One contract: quote, IV, model price, Greeks, mid/IV history and curves.

    ``history.iv`` is the vendor IV stored on each snapshot (null when absent);
    the analytics IV is solved here from the newest quote.
    """
    oc = session.get(OptionContract, contract_id)
    inst = session.get(Instrument, contract_id) if oc is not None else None
    if oc is None or inst is None:
        return _contract_unavailable(f"unknown contract {contract_id}")
    info = {
        "contract_id": oc.instrument_id,
        "underlying_id": oc.underlying_instrument_id,
        "symbol": inst.display_symbol,
        "strike": dec_str(oc.strike),
        "right": oc.right,
        "expiry": oc.expiry.isoformat(),
        "exercise_style": oc.style,
    }
    snaps = session.scalars(
        select(OptionChainSnapshot)
        .where(OptionChainSnapshot.contract_id == contract_id)
        .order_by(OptionChainSnapshot.snapshot_ts.desc())
        .limit(HISTORY_LIMIT)
    ).all()
    if not snaps:
        from app.api.option_marks import ensure_option_snapshot_and_mark

        if ensure_option_snapshot_and_mark(session, contract_id):
            snaps = session.scalars(
                select(OptionChainSnapshot)
                .where(OptionChainSnapshot.contract_id == contract_id)
                .order_by(OptionChainSnapshot.snapshot_ts.desc())
                .limit(HISTORY_LIMIT)
            ).all()
    if not snaps:
        return _contract_unavailable(
            f"{NO_CHAIN_SOURCE}: no snapshot stored for this contract", info
        )
    snap = snaps[0]
    src, ts = snap.source, snap.snapshot_ts
    as_of = ts.isoformat()
    mid, reject = quote_reason(snap.bid, snap.ask)
    quote = {
        "bid": ok(snap.bid, src, ts)
        if snap.bid is not None
        else missing("no bid stored", src, as_of),
        "ask": ok(snap.ask, src, ts)
        if snap.ask is not None
        else missing("no ask stored", src, as_of),
        "mid": ok(mid, src, ts)
        if mid is not None
        else missing("no two-sided quote", src, as_of),
        "quote_status": ok(f"rejected: {reject}" if reject else "ok", src, ts),
        "as_of": as_of,
    }
    history = []
    for h in reversed(snaps):
        h_mid = quote_reason(h.bid, h.ask)[0]
        history.append(
            {
                "ts": h.snapshot_ts.isoformat(),
                "mid": dec_str(h_mid) if h_mid is not None else None,
                "iv": dec_str(h.iv_vendor) if h.iv_vendor is not None else None,
            }
        )

    def no_analytics(reason: str) -> dict:
        m = missing(reason, src, as_of)
        return dict.fromkeys(
            ("iv", "model_price", "delta", "gamma", "theta", "vega", "rho"), m
        )

    out = {
        "status": "ok",
        "reason": None,
        "contract": info,
        "quote": quote,
        "analytics": no_analytics("needs an identified IV"),
        "history": history,
        "variance_curves": {"vs_spot": [], "vs_vol": [], "vs_days": []},
    }
    # Time runs from the quote's as-of date, not today.
    days = (oc.expiry - ts.date()).days
    if days <= 0:
        out["analytics"] = no_analytics("contract has expired")
        return out
    t_float = days / 365
    rate = _rate_for(session, days)
    r_cont = math.log1p(float(rate[0]) / 100) if rate else None
    surf = latest_surface_input(session, oc.underlying_instrument_id, oc.expiry)
    if r_cont is None or surf is None:
        out["analytics"] = no_analytics(
            "IV needs a stored " + ("rate curve" if r_cont is None else "forward")
        )
        return out
    q_cont = 0.0
    spot_px = float(surf.forward) * math.exp(-r_cont * t_float)
    if mid is None or reject:
        out["analytics"] = no_analytics(
            f"not identified: quote {reject or 'has no mid'}"
        )
        return out
    right = OptionType.CALL if oc.right == "C" else OptionType.PUT
    strike = float(oc.strike)
    # No-arbitrage bounds on the mid: a call lies between intrinsic value and spot,
    # a put between intrinsic value and strike. Outside them the quote is bad.
    if right is OptionType.CALL:
        lower, upper = max(spot_px - strike, 0.0), spot_px
    else:
        lower, upper = max(strike - spot_px, 0.0), strike
    if float(mid) < lower - 1e-9:
        out["analytics"] = no_analytics(
            "quote below intrinsic value (stale or crossed)"
        )
        return out
    if float(mid) > upper + 1e-9:
        out["analytics"] = no_analytics(
            "quote above the no-arbitrage bound (stale or crossed)"
        )
        return out
    try:
        iv = _implied_vol(
            mid, spot_px, strike, t_float, r_cont, q_cont, right, oc.style, model
        )
    except ValueError as exc:
        out["analytics"] = no_analytics(f"not identified: {exc}")
        return out
    how = "CRR, bumped" if model == "crr" and oc.style == "American" else "BSM"
    g = _greeks_at(spot_px, strike, t_float, r_cont, iv, q_cont, right, oc.style, model)
    derived = f"derived from {src} ({how})"
    model_val = missing(MODEL_NOT_FITTED, src, as_of)
    fitted = session.scalar(
        select(VolSurface)
        .where(VolSurface.underlying_id == oc.underlying_instrument_id)
        .order_by(VolSurface.as_of_ts.desc())
        .limit(1)
    )
    fit_slice = (
        nearest_slice((fitted.params or {}).get("slices") or [], t_float)
        if fitted is not None
        else None
    )
    if fit_slice is not None and fitted is not None:
        mv = slice_iv(fit_slice, math.log(strike / float(surf.forward)), t_float)
        if mv is None:
            model_val = missing(
                "strike outside the fitted slice's quoted range", src, as_of
            )
        else:
            mp = _model_price(
                spot_px, strike, t_float, r_cont, mv, q_cont, right, oc.style, model
            )
            model_val = ok(
                dec_str(mp), f"derived from {fitted.source} (fitted slice)", ts
            )
    out["analytics"] = {
        "iv": ok(dec_str(iv), f"derived from {src} (IV solve)", ts),
        "model_price": model_val,
        "delta": ok(dec_str(g.delta), derived, ts),
        "gamma": ok(dec_str(g.gamma), derived, ts),
        "theta": ok(dec_str(g.theta / 365.0), derived, ts),
        "vega": ok(dec_str(g.vega / 100.0), derived, ts),
        "rho": ok(dec_str(g.rho / 100.0), derived, ts),
    }
    out["variance_curves"] = _curves(
        spot_px, strike, t_float, r_cont, iv, q_cont, right, oc.style, model, days
    )
    return out


def _summary(
    priced: int,
    rejected: int,
    calls: list[Decimal],
    puts: list[Decimal],
    *,
    parity_count: int | None = None,
    vertical_count: int | None = None,
    last_ts: dt.datetime | None = None,
) -> list[dict]:
    """Model vs market summary. Gap rows are unavailable with no model values."""
    all_gaps = [abs(g) for g in calls + puts]
    none = missing("no model values stored (#108)")
    if all_gaps:
        ordered = sorted(all_gaps)
        mid_i = len(ordered) // 2
        median = (
            ordered[mid_i]
            if len(ordered) % 2
            else (ordered[mid_i - 1] + ordered[mid_i]) / 2
        )
        median_val = ok(median, "derived from chain rows", None)
        max_val = ok(max(all_gaps), "derived from chain rows", None)
    else:
        median_val = max_val = none
    mean_calls = (
        ok(sum(calls) / len(calls), "derived from chain rows", None) if calls else none
    )
    mean_puts = (
        ok(sum(puts) / len(puts), "derived from chain rows", None) if puts else none
    )
    as_of_str = last_ts.isoformat() if last_ts is not None else None
    parity_val = (
        ok(parity_count, "derived from chain mids", last_ts)
        if parity_count is not None
        else missing(
            "needs forward, rate curve, and matched call/put pairs", None, as_of_str
        )
    )
    vertical_val = (
        ok(vertical_count, "derived from chain mids", last_ts)
        if vertical_count is not None
        else missing("needs chain mids", None, as_of_str)
    )
    return [
        {
            "label": "Contracts priced",
            "value": ok(priced, "derived from chain rows", None),
        },
        {
            "label": "Quotes rejected",
            "value": ok(rejected, "derived from chain rows", None),
        },
        {"label": "Median |gap|", "value": median_val},
        {"label": "Mean gap calls", "value": mean_calls},
        {"label": "Mean gap puts", "value": mean_puts},
        {"label": "Max |gap|", "value": max_val},
        {"label": "Parity flags", "value": parity_val},
        {"label": "Vertical flags", "value": vertical_val},
    ]


@router.post("/price", response_model=PriceResponse)
def price(req: PriceIn) -> dict:
    """European BSM or American CRR price and Greeks from request inputs.

    Discrete dividends are escrowed out of the spot (escrowed-dividend model) and
    the price uses q = 0. A continuous yield (``div_yield``) is passed as q. CRR
    Greeks are not computed, so they come back unavailable.
    """
    today = dt.date.today()
    source = f"computed from request inputs ({req.model})"
    as_of = today.isoformat()
    try:
        spot = float(dec(req.spot))
        strike = float(dec(req.strike))
        vol = float(dec(req.vol))
        rate = float(dec(req.rate))
        q = float(dec(req.div_yield)) if req.div_yield is not None else 0.0
        t = req.days / 365.0
        if req.dividends:
            pairs = [(d.days / 365.0, float(dec(d.amount))) for d in req.dividends]
            spot, _used = escrowed_spot(spot, rate, t, pairs)
            q = 0.0
        right = OptionType.CALL if req.type == "call" else OptionType.PUT
        if req.model == "crr":
            value = crr_price(
                spot, strike, t, rate, vol, right, ExerciseStyle.AMERICAN, q
            )
        else:
            value = bsm_price(spot, strike, t, rate, vol, right, q)
        if req.model == "crr":
            greeks = _crr_greeks(spot, strike, t, rate, vol, right, q)
        else:
            greeks = bsm_greeks(spot, strike, t, rate, vol, right, q)
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail={"code": "invalid_input", "reason": str(exc)}
        ) from exc
    g_vals = {
        "delta": ok(dec_str(greeks.delta), source, as_of),
        "gamma": ok(dec_str(greeks.gamma), source, as_of),
        "theta": ok(dec_str(greeks.theta / 365.0), source, as_of),
        "vega": ok(dec_str(greeks.vega / 100.0), source, as_of),
        "rho": ok(dec_str(greeks.rho / 100.0), source, as_of),
    }
    return {"status": "ok", "price": ok(dec_str(value), source, as_of), **g_vals}
