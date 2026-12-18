"""Volatility surface routes (#215).

Stored snapshots only: ``vol_grid_daily`` (ATM and delta-bucket IV by tenor),
``vol_metrics_daily`` (IV30, IV90, HV20, IV rank, skew, expected move),
``vol_surfaces`` / ``vol_surface_inputs`` (forwards, rates, dividends, borrow),
and ``option_chain_snapshots`` (prices). Nothing is fitted here: a fit (#108) and
the metrics (#109) write those tables. A missing table row is reported as
unavailable with a reason, never as a number. Every value is a ``Val``.

IV rank and percentile return ``warming_up`` until 252 metrics days are stored.
Requests for a past ``asof`` date get an immutable cache header, because stored
dates never change.
"""

from __future__ import annotations

import datetime as dt
import math
import re
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel
from sqlalchemy import func, select

from app.api.db.models_market import (
    OptionChainSnapshot,
    VolGridDaily,
    VolMetricsDaily,
    VolSurface,
    VolSurfaceInput,
)
from app.api.db.models_pf import Lot, WatchlistItem
from app.api.db.models_ref import Instrument, OptionContract
from app.api.deps import SessionDep
from app.api.option_surface import ensure_surface_for_underlying
from app.api.routers.options import quote_reason
from app.api.vals import (
    Val,
    dec_str,
    latest_close,
    missing,
    ok,
    resolve_underlying,
)
from app.worker import ondemand

router = APIRouter(prefix="/api/surface", tags=["surface"])

DELTA_BUCKETS = ["10P", "25P", "50", "25C", "10C"]
GRID_MAX_ROWS = 60  # docs/spec: grid capped at 60 x 40 nodes
GRID_MAX_COLS = 40
QUOTE_MAX = 2000
IV_RANK_WINDOW = 252  # trading days of IV history before rank is shown
LOOKBACKS = {"1M": 31, "3M": 92, "6M": 183, "1Y": 366}
NO_SNAPSHOT = "No chain snapshot stored yet"
NO_METRICS = "No volatility metrics stored yet"
RICH_CHEAP_UNDEFINED = "needs IV rank or IV30 and HV20 stored"
# Adrian's rule (2026-12-08): IV rank once a name has a year of history, else IV30/HV20.
RICH_IVR, CHEAP_IVR = Decimal("70"), Decimal("30")
RICH_IV_HV, CHEAP_IV_HV = Decimal("1.20"), Decimal("0.90")
Lookback = Literal["1M", "3M", "6M", "1Y"]

_TENOR = re.compile(r"^(\d+)([MY])$")


# ---- response models ----


class SurfaceHeader(BaseModel):
    iv30: Val
    iv_rank: Val
    iv_pctl: Val
    source: str | None = None
    as_of: str | None = None


class QuotePoint(BaseModel):
    """One quoted point behind a fitted slice: row index, strike as % of forward, IV."""

    row: int
    x: str
    iv: str


class SurfaceGridResponse(BaseModel):
    status: Literal["ok", "unavailable"]
    reason: str | None = None
    header: SurfaceHeader
    rows: list[str]
    cols: list[str]
    cells: list[list[Val]]
    legend: dict[str, str | None]
    # Per row, the IV at the at-the-money column (100% of forward or 50 delta).
    atm: list[str | None] = []
    # The quoted points the fit used (moneyness axis only; empty if not stored).
    quotes: list[QuotePoint] = []
    # Same shape as cells: true where the cell lies outside the quoted strike range.
    extrapolated: list[list[bool]] = []


class TermPoint(BaseModel):
    tenor: str
    years: str | None
    iv: Val


class SmilePoint(BaseModel):
    x_label: str
    iv: Val


class TermResponse(BaseModel):
    status: Literal["ok", "unavailable"]
    reason: str | None = None
    term: list[TermPoint]
    smile: list[SmilePoint]
    structure: Val
    ratio_3m_30d: Val
    spread_pts: Val


class IvHvMeasure(BaseModel):
    label: str
    value: Val


class IvHvResponse(BaseModel):
    status: Literal["ok", "unavailable"]
    reason: str | None = None
    measures: list[IvHvMeasure]
    series: dict[str, list[list[str]]]


class SmileQuote(BaseModel):
    """A quoted point behind the fitted smile, as % of forward and IV."""

    x: str
    iv: Val


class SmileTerm(BaseModel):
    label: str
    reason: str | None = None
    points: list[SmilePoint]
    # Quote dots for the nearest stored expiry (moneyness axis only).
    quotes: list[SmileQuote] = []
    # Quotes left out as implausible bad prints (moneyness axis only).
    quotes_dropped: int | None = None
    # Quotes beyond the fitted range: counted, not drawn (moneyness axis only).
    quotes_outside_fit: int | None = None


class SmileResponse(BaseModel):
    status: Literal["ok", "unavailable"]
    reason: str | None = None
    terms: list[SmileTerm]


class SkewNow(BaseModel):
    tenor: str
    rr25: Val
    bf25: Val
    rr10: Val


class SkewResponse(BaseModel):
    status: Literal["ok", "unavailable"]
    reason: str | None = None
    now: list[SkewNow]
    series: dict[str, list[list[str]]]


class ForwardRow(BaseModel):
    expiry: str
    forward: Val
    parity_residual: Val
    strikes_used: int
    rate: Val
    rate_curve_date: str | None = None
    implied_dividend: Val
    borrow: Val


class RowsResponse(BaseModel):
    status: Literal["ok", "unavailable"]
    reason: str | None = None
    rows: list[ForwardRow]


class DivEntry(BaseModel):
    ex_date: str
    amount: Val
    kind: str | None = None
    source: str | None = None


class DivRow(BaseModel):
    expiry: str
    implied_yield: Val
    entries: list[DivEntry]


class DividendsResponse(BaseModel):
    status: Literal["ok", "unavailable"]
    reason: str | None = None
    rows: list[DivRow]


class PriceRow(BaseModel):
    label: str
    bid: Val
    ask: Val
    mid: Val
    last: Val
    volume: Val
    open_interest: Val
    quote_status: Val


class PricesResponse(BaseModel):
    status: Literal["ok", "unavailable"]
    reason: str | None = None
    rows: list[PriceRow]
    as_of: str | None = None


class ExpectedMoveRow(BaseModel):
    expiry: str
    move_pct: Val
    move_abs: Val


class ExpectedMoveResponse(BaseModel):
    status: Literal["ok", "unavailable"]
    reason: str | None = None
    rows: list[ExpectedMoveRow]


class DatesResponse(BaseModel):
    status: Literal["ok", "unavailable"]
    reason: str | None = None
    dates: list[str]


class RichCheapRow(BaseModel):
    symbol: str
    last: Val
    iv30: Val
    ivr: Val
    ivp: Val
    rich_cheap: Val
    term_30_90: Val
    skew_25d: Val
    hv20: Val
    iv_hv: Val
    exp_move_1m: Val
    as_of: str | None = None


class RichCheapResponse(BaseModel):
    status: Literal["ok", "unavailable"]
    reason: str | None = None
    rows: list[RichCheapRow]
    next: str | None = None
    as_of: str | None = None


# ---- helpers ----


def _end_of(asof: dt.date | None) -> dt.datetime | None:
    """Exclusive upper bound for timestamps on an as-of day (UTC)."""
    if asof is None:
        return None
    return dt.datetime.combine(asof + dt.timedelta(days=1), dt.time(), tzinfo=dt.UTC)


def _cache_if_past(response: Response, asof: dt.date | None) -> None:
    """Stored dates never change, so a past as-of response is cacheable indefinitely."""
    if asof is not None and asof < dt.date.today():
        response.headers["Cache-Control"] = "public, max-age=86400, immutable"


def _tenor_months(tenor: str) -> int | None:
    m = _TENOR.match(tenor)
    if not m:
        return None
    n = int(m.group(1))
    return n if m.group(2) == "M" else n * 12


_TENOR_DAYS = {"D": 1, "W": 7, "M": 30, "Y": 365}
_TENOR_ANY = re.compile(r"^(\d+)([DWMY])$")


def _tenor_key(tenor: str) -> tuple[int, str]:
    """Shortest first by days, so 1W sorts before 1M and 1Y last."""
    m = _TENOR_ANY.match(tenor)
    days = int(m.group(1)) * _TENOR_DAYS[m.group(2)] if m else 10**6
    return (days, tenor)


def _grid_date(
    session: SessionDep, underlying_id: int, asof: dt.date | None
) -> dt.date | None:
    stmt = select(func.max(VolGridDaily.grid_date)).where(
        VolGridDaily.underlying_id == underlying_id
    )
    if asof is not None:
        stmt = stmt.where(VolGridDaily.grid_date <= asof)
    return session.scalar(stmt)


def _grid_rows(
    session: SessionDep, underlying_id: int, day: dt.date
) -> dict[tuple[str, str], VolGridDaily]:
    rows = session.scalars(
        select(VolGridDaily).where(
            VolGridDaily.underlying_id == underlying_id, VolGridDaily.grid_date == day
        )
    ).all()
    return {(r.tenor, r.delta_bucket): r for r in rows}


def _grid_tenors(grid: dict[tuple[str, str], VolGridDaily]) -> list[str]:
    return sorted({t for t, _ in grid}, key=_tenor_key)


def _iv_cell(row: VolGridDaily | None) -> Val:
    if row is None:
        return missing("no stored IV for this tenor and delta bucket")
    return ok(row.iv, row.source, row.grid_date)


def _metrics_rows(
    session: SessionDep, underlying_id: int, asof: dt.date | None
) -> list[VolMetricsDaily]:
    stmt = select(VolMetricsDaily).where(VolMetricsDaily.underlying_id == underlying_id)
    if asof is not None:
        stmt = stmt.where(VolMetricsDaily.metrics_date <= asof)
    return list(session.scalars(stmt.order_by(VolMetricsDaily.metrics_date)).all())


def _iv_rank_val(
    session: SessionDep, underlying_id: int, asof: dt.date | None, column: str
) -> dict:
    """IV rank or percentile. Under one year of stored IV history it is warming up."""
    stmt = select(func.count()).where(
        VolMetricsDaily.underlying_id == underlying_id,
        VolMetricsDaily.iv30.is_not(None),
    )
    if asof is not None:
        stmt = stmt.where(VolMetricsDaily.metrics_date <= asof)
    count = session.scalar(stmt) or 0
    label = "IV rank" if column == "iv_rank" else "IV percentile"
    if count < IV_RANK_WINDOW:
        return missing(
            f"{label} warming up ({count} of {IV_RANK_WINDOW} days)",
            status="warming_up",
        )
    latest = _metrics_rows(session, underlying_id, asof)[-1]
    value = getattr(latest, column)
    if value is None:
        return missing(f"{column} not stored for {latest.metrics_date.isoformat()}")
    return ok(value, latest.source, latest.metrics_date)


def _latest_metrics(
    session: SessionDep, underlying_id: int, asof: dt.date | None
) -> VolMetricsDaily | None:
    rows = _metrics_rows(session, underlying_id, asof)
    return rows[-1] if rows else None


def _latest_surface(
    session: SessionDep, underlying_id: int, asof: dt.date | None
) -> VolSurface | None:
    stmt = select(VolSurface).where(VolSurface.underlying_id == underlying_id)
    end = _end_of(asof)
    if end is not None:
        stmt = stmt.where(VolSurface.as_of_ts < end)
    ordered = stmt.order_by(VolSurface.as_of_ts.desc()).limit(1)
    surf = session.scalar(ordered)
    if surf is None and ensure_surface_for_underlying(
        session, underlying_id, as_of=asof
    ):
        surf = session.scalar(ordered)
    return surf


def _header(session: SessionDep, u: Instrument, asof: dt.date | None) -> dict:
    m = _latest_metrics(session, u.id, asof)
    if m is None:
        none = missing(NO_METRICS)
        return {
            "iv30": none,
            "iv_rank": none,
            "iv_pctl": none,
            "source": None,
            "as_of": None,
        }
    iv30 = (
        ok(m.iv30, m.source, m.metrics_date)
        if m.iv30 is not None
        else missing("IV30 not stored", m.source, m.metrics_date)
    )
    return {
        "iv30": iv30,
        "iv_rank": _iv_rank_val(session, u.id, asof, "iv_rank"),
        "iv_pctl": _iv_rank_val(session, u.id, asof, "iv_percentile"),
        "source": m.source,
        "as_of": m.metrics_date.isoformat(),
    }


def _series(rows: list[VolMetricsDaily], attr: str) -> list[list[str]]:
    return [
        [r.metrics_date.isoformat(), dec_str(getattr(r, attr))]
        for r in rows
        if getattr(r, attr) is not None
    ]


def _parse_terms(terms: str) -> list[str]:
    parsed = [t.strip() for t in terms.split(",") if t.strip()]
    if not parsed:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_terms", "reason": "give at least one tenor"},
        )
    return parsed


# ---- routes (richcheap comes before /{id}, or the path reads as a symbol) ----


@router.get("/richcheap", response_model=RichCheapResponse)
def richcheap(
    session: SessionDep,
    universe: str = "all",
    sort: Literal["symbol", "iv_rank:desc", "iv_rank:asc"] = "symbol",
    limit: int = Query(500, ge=1, le=500),
) -> dict:
    """Vol rich/cheap screener over a universe: all, holdings and/or watchlist."""
    parts = {p.strip() for p in universe.split(",") if p.strip()}
    if not parts or not parts <= {"all", "holdings", "watchlist"}:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "invalid_universe",
                "reason": "use all, holdings, watchlist",
            },
        )
    ids: set[int] = set()
    if "all" in parts:
        ids |= set(
            session.scalars(
                select(Instrument.id).where(
                    Instrument.kind.in_(("equity", "etf")),
                    Instrument.is_active.is_(True),
                )
            ).all()
        )
    if "watchlist" in parts:
        ids |= set(session.scalars(select(WatchlistItem.instrument_id)).all())
    if "holdings" in parts:
        ids |= set(
            session.scalars(
                select(Lot.instrument_id)
                .where(Lot.open_quantity > Lot.closed_quantity)
                .distinct()
            ).all()
        )
    instruments = (
        session.scalars(
            select(Instrument)
            .where(Instrument.id.in_(ids), Instrument.kind.in_(("equity", "etf")))
            .order_by(Instrument.display_symbol)
        ).all()
        if ids
        else []
    )
    today = dt.date.today()
    rows: list[dict] = []
    latest_asof: dt.date | None = None
    for inst in instruments:
        m = _latest_metrics(session, inst.id, None)
        close = latest_close(session, inst.id, today)
        last = (
            ok(close.close, close.source, close.trade_date)
            if close
            else missing("no stored close")
        )
        if m is None:
            none = missing(NO_METRICS)
            rows.append(
                {
                    "symbol": inst.display_symbol,
                    "last": last,
                    "iv30": none,
                    "ivr": none,
                    "ivp": none,
                    "rich_cheap": missing(RICH_CHEAP_UNDEFINED),
                    "term_30_90": none,
                    "skew_25d": none,
                    "hv20": none,
                    "iv_hv": none,
                    "exp_move_1m": none,
                    "as_of": None,
                }
            )
            continue
        latest_asof = (
            m.metrics_date if latest_asof is None else max(latest_asof, m.metrics_date)
        )
        iv30 = (
            ok(m.iv30, m.source, m.metrics_date)
            if m.iv30 is not None
            else missing("IV30 not stored", m.source, m.metrics_date)
        )
        hv = (
            ok(m.hv20, m.source, m.metrics_date)
            if m.hv20 is not None
            else missing("HV20 not stored", m.source, m.metrics_date)
        )
        if m.iv30 is not None and m.hv20 is not None and m.hv20 > 0:
            iv_hv = ok(
                (m.iv30 / m.hv20).quantize(Decimal("0.0001")), m.source, m.metrics_date
            )
        else:
            iv_hv = missing(
                "IV/HV needs IV30 and HV20 stored", m.source, m.metrics_date
            )
        # Vol points (IV x 100): 90D minus 30D ATM IV, and the 25-delta risk reversal.
        term = (
            ok(
                ((m.iv90 - m.iv30) * 100).quantize(Decimal("0.01")),
                m.source,
                m.metrics_date,
            )
            if m.iv30 is not None and m.iv90 is not None
            else missing("30-90 needs IV30 and IV90", m.source, m.metrics_date)
        )
        skew = (
            ok((m.rr25 * 100).quantize(Decimal("0.01")), m.source, m.metrics_date)
            if m.rr25 is not None
            else missing("25D skew not stored", m.source, m.metrics_date)
        )
        em = _expected_move_1m(m)
        ivr_val = _iv_rank_val(session, inst.id, None, "iv_rank")
        rows.append(
            {
                "symbol": inst.display_symbol,
                "last": last,
                "iv30": iv30,
                "ivr": ivr_val,
                "ivp": _iv_rank_val(session, inst.id, None, "iv_percentile"),
                "rich_cheap": _rich_cheap(ivr_val, iv_hv, m.source, m.metrics_date),
                "term_30_90": term,
                "skew_25d": skew,
                "hv20": hv,
                "iv_hv": iv_hv,
                "exp_move_1m": em,
                "as_of": m.metrics_date.isoformat(),
            }
        )
    if not rows:
        return {
            "status": "unavailable",
            "reason": f"No instruments stored for universe {universe}",
            "rows": [],
            "next": None,
            "as_of": None,
        }
    if sort.startswith("iv_rank"):

        def key(r: dict) -> tuple[int, Decimal]:
            v = r["ivr"]
            if v["status"] != "ok":
                return (1, Decimal(0))
            d = Decimal(v["value"])
            return (0, -d if sort.endswith("desc") else d)

        rows.sort(key=key)
    rows = rows[:limit]
    return {
        "status": "ok",
        "reason": None,
        "rows": rows,
        "next": None,
        "as_of": latest_asof.isoformat() if latest_asof else None,
    }


def _rich_cheap(ivr: dict, iv_hv: dict, source: str | None, day: dt.date) -> dict:
    """Rich, Cheap or Fair: IV rank (70, 30) if stored, else IV30/HV20 (1.2, 0.9)."""
    if ivr["status"] == "ok":
        v = Decimal(str(ivr["value"]))
        label = "Rich" if v >= RICH_IVR else "Cheap" if v <= CHEAP_IVR else "Fair"
        return ok(label, source, day)
    if iv_hv["status"] == "ok":
        v = Decimal(str(iv_hv["value"]))
        label = "Rich" if v >= RICH_IV_HV else "Cheap" if v <= CHEAP_IV_HV else "Fair"
        return ok(label, source, day)
    return missing(RICH_CHEAP_UNDEFINED, source, day)


def _expected_move_1m(m: VolMetricsDaily) -> dict:
    """The stored move for the expiry nearest 30 days out (within 10 days of it)."""
    items = m.expected_move if isinstance(m.expected_move, list) else None
    if items is None:
        return missing("no expected move stored", m.source, m.metrics_date)
    best: tuple[int, Any] | None = None
    for item in items:
        if not isinstance(item, dict) or item.get("move_pct") is None:
            continue
        if item.get("tenor") == "1M":
            return ok(item["move_pct"], m.source, m.metrics_date)
        try:
            days = (dt.date.fromisoformat(str(item["expiry"])) - m.metrics_date).days
        except (KeyError, ValueError):
            continue
        gap = abs(days - 30)
        if gap <= 10 and (best is None or gap < best[0]):
            best = (gap, item["move_pct"])
    if best is None:
        return missing(
            "no stored expiry within 10 days of 30D", m.source, m.metrics_date
        )
    return ok(best[1], m.source, m.metrics_date)


@router.get("/{id}", response_model=SurfaceGridResponse)
def grid(
    id: str,
    session: SessionDep,
    response: Response,
    axis: Literal["delta", "moneyness"] = "delta",
    asof: dt.date | None = None,
) -> dict:
    """The surface grid: tenors by delta buckets from the stored grid."""
    _cache_if_past(response, asof)
    u = resolve_underlying(session, id)
    if u is not None:
        # A searched company's chain and surface load now if they are not stored yet.
        ondemand.ensure("chain", u.id)
    empty_header = {
        "iv30": missing(NO_METRICS),
        "iv_rank": missing(NO_METRICS),
        "iv_pctl": missing(NO_METRICS),
        "source": None,
        "as_of": None,
    }
    base = {
        "header": empty_header,
        "rows": [],
        "cols": [],
        "cells": [],
        "legend": {"min": None, "max": None},
    }
    if u is None:
        return {"status": "unavailable", "reason": f"unknown security {id}", **base}
    base["header"] = _header(session, u, asof)
    if axis == "moneyness":
        return _moneyness_grid(session, u.id, asof, base)
    day = _grid_date(session, u.id, asof)
    if day is None:
        return {"status": "unavailable", "reason": NO_SNAPSHOT, **base}
    cells_map = _grid_rows(session, u.id, day)
    tenors = _grid_tenors(cells_map)[:GRID_MAX_ROWS]
    cols = DELTA_BUCKETS[:GRID_MAX_COLS]
    cells = [[_iv_cell(cells_map.get((t, b))) for b in cols] for t in tenors]
    values = [Decimal(c["value"]) for r in cells for c in r if c["status"] == "ok"]
    legend = {
        "min": dec_str(min(values)) if values else None,
        "max": dec_str(max(values)) if values else None,
    }
    atm_col = cols.index("50") if "50" in cols else None
    atm = [
        row[atm_col]["value"]
        if atm_col is not None and row[atm_col]["status"] == "ok"
        else None
        for row in cells
    ]
    return {
        "status": "ok",
        "reason": None,
        "header": base["header"],
        "rows": tenors,
        "cols": cols,
        "cells": cells,
        "legend": legend,
        "atm": atm,
    }


MONEYNESS_POINTS = (80, 90, 95, 100, 105, 110, 120)


def _svi_iv(params: dict[str, Any], t: float, strike_pct: int) -> float | None:
    """SVI implied vol at K/F = strike_pct %, from stored raw SVI parameters."""
    a, b, rho = params["a"], params["b"], params["rho"]
    m, sigma = params["m"], params["sigma"]
    k = math.log(strike_pct / 100)
    w = a + b * (rho * (k - m) + math.sqrt((k - m) ** 2 + sigma**2))
    if t <= 0 or w <= 0:
        return None
    return math.sqrt(w / t)


def _raw_iv(sl: dict[str, Any], t: float, strike_pct: int) -> float | None:
    """IV from stored raw_interp points, linear in k, only inside the fitted range."""
    ks, ws = sl.get("log_moneyness"), sl.get("total_variance")
    if not ks or not ws or t <= 0:
        return None
    k = math.log(strike_pct / 100)
    if k < ks[0] or k > ks[-1]:
        return None
    for i in range(1, len(ks)):
        if k <= ks[i]:
            span = ks[i] - ks[i - 1]
            lam = 0.0 if span == 0 else (k - ks[i - 1]) / span
            w = (1 - lam) * ws[i - 1] + lam * ws[i]
            return math.sqrt(w / t) if w > 0 else None
    return None


def _moneyness_grid(
    session: SessionDep, underlying_id: int, asof: dt.date | None, base: dict
) -> dict:
    """Expiries by strike as % of forward, evaluated from the stored SVI slices."""
    stmt = (
        select(VolSurface)
        .where(VolSurface.underlying_id == underlying_id)
        .order_by(VolSurface.as_of_ts.desc())
        .limit(1)
    )
    if asof is not None:
        stmt = stmt.where(func.date(VolSurface.as_of_ts) <= asof)
    surf = session.scalar(stmt)
    if surf is None and ensure_surface_for_underlying(
        session, underlying_id, as_of=asof
    ):
        surf = session.scalar(stmt)
    if surf is None:
        return {"status": "unavailable", "reason": NO_SNAPSHOT, **base}
    day = surf.as_of_ts.date()
    slices = [
        sl
        for sl in (surf.params or {}).get("slices", [])
        if sl.get("params") is not None or sl.get("log_moneyness")
    ]
    if not slices:
        return {
            "status": "unavailable",
            "reason": f"stored {surf.model} surface has no per-expiry points to read",
            **base,
        }
    used = slices[:GRID_MAX_ROWS]
    rows = [f"{round(sl['expiry_years'] * 365)}D" for sl in used]
    cols = [f"{p}%" for p in MONEYNESS_POINTS]
    cells = []
    extrapolated = []
    values: list[Decimal] = []
    quotes: list[dict[str, Any]] = []
    atm: list[str | None] = []
    atm_col = MONEYNESS_POINTS.index(100)
    for ri, sl in enumerate(used):
        t = float(sl["expiry_years"])
        ks = sl.get("log_moneyness") or []
        forward = sl.get("forward")
        if not ks and forward and sl.get("strikes_used"):
            ks = sorted(math.log(k / forward) for k in sl["strikes_used"])
        lo, hi = (min(ks), max(ks)) if ks else (None, None)
        line = []
        flags = []
        for p in MONEYNESS_POINTS:
            iv = (
                _svi_iv(sl["params"], t, p)
                if sl.get("params") is not None
                else _raw_iv(sl, t, p)
            )
            k = math.log(p / 100)
            flags.append(lo is not None and (k < lo or k > hi))
            if iv is None:
                line.append(missing("outside the quoted strike range"))
            else:
                d = Decimal(repr(round(iv, 8)))
                values.append(d)
                line.append(ok(d, surf.source, day))
        cells.append(line)
        extrapolated.append(flags)
        atm.append(line[atm_col]["value"] if line[atm_col]["status"] == "ok" else None)
        for k, w in zip(
            sl.get("log_moneyness") or [], sl.get("total_variance") or [], strict=False
        ):
            if w > 0 and t > 0:
                quotes.append(
                    {
                        "row": ri,
                        "x": f"{100 * math.exp(k):.2f}",
                        "iv": f"{math.sqrt(w / t):.8f}",
                    }
                )
    return {
        "status": "ok",
        "reason": None,
        "header": base["header"],
        "rows": rows,
        "cols": cols,
        "cells": cells,
        "legend": {
            "min": dec_str(min(values)) if values else None,
            "max": dec_str(max(values)) if values else None,
        },
        "atm": atm,
        "quotes": quotes,
        "extrapolated": extrapolated,
    }


@router.get("/{id}/term", response_model=TermResponse)
def term(
    id: str,
    session: SessionDep,
    response: Response,
    x: Literal["atm"] = "atm",
    asof: dt.date | None = None,
) -> dict:
    """ATM term structure, a 3M smile and the 3M/30D structure."""
    _cache_if_past(response, asof)
    empty = {
        "term": [],
        "smile": [],
        "structure": missing(NO_SNAPSHOT),
        "ratio_3m_30d": missing(NO_SNAPSHOT),
        "spread_pts": missing(NO_SNAPSHOT),
    }
    u = resolve_underlying(session, id)
    if u is not None:
        # A searched company's chain and surface load now if they are not stored yet.
        ondemand.ensure("chain", u.id)
    if u is None:
        return {"status": "unavailable", "reason": f"unknown security {id}", **empty}
    day = _grid_date(session, u.id, asof)
    if day is None:
        return {"status": "unavailable", "reason": NO_SNAPSHOT, **empty}
    grid_rows = _grid_rows(session, u.id, day)
    tenors = _grid_tenors(grid_rows)
    terms = [
        {
            "tenor": t,
            "years": dec_str(Decimal(_tenor_months(t)) / 12)
            if _tenor_months(t)
            else dec_str(Decimal(_tenor_key(t)[0]) / 365)
            if _tenor_key(t)[0] < 10**6
            else None,
            "iv": _iv_cell(grid_rows.get((t, "50"))),
        }
        for t in tenors
    ]
    smile = [
        {"x_label": b, "iv": _iv_cell(grid_rows.get(("3M", b)))} for b in DELTA_BUCKETS
    ]
    short = grid_rows.get(("1M", "50"))
    long_ = grid_rows.get(("3M", "50"))
    if short is not None and long_ is not None:
        s, l_ = short.iv, long_.iv
        label = "Contango" if l_ > s else "Backwardation" if l_ < s else "Flat"
        structure = ok(label, short.source, day)
        ratio = (
            ok((l_ / s).quantize(Decimal("0.000001")), short.source, day)
            if s > 0
            else missing("1M ATM IV is zero")
        )
        spread = ok(((l_ - s) * 100).quantize(Decimal("0.01")), short.source, day)
    else:
        none = missing("needs stored 1M and 3M ATM IV")
        structure = ratio = spread = none
    return {
        "status": "ok",
        "reason": None,
        "term": terms,
        "smile": smile,
        "structure": structure,
        "ratio_3m_30d": ratio,
        "spread_pts": spread,
    }


@router.get("/{id}/ivhv", response_model=IvHvResponse)
def ivhv(
    id: str,
    session: SessionDep,
    response: Response,
    lookback: Lookback = "1Y",
    asof: dt.date | None = None,
) -> dict:
    """IV30 against HV20 over a lookback, with the current measures."""
    _cache_if_past(response, asof)
    u = resolve_underlying(session, id)
    if u is not None:
        # A searched company's chain and surface load now if they are not stored yet.
        ondemand.ensure("chain", u.id)
    if u is None:
        return {
            "status": "unavailable",
            "reason": f"unknown security {id}",
            "measures": [],
            "series": {"iv30": [], "hv20": []},
        }
    latest = _latest_metrics(session, u.id, asof)
    if latest is None:
        return {
            "status": "unavailable",
            "reason": NO_METRICS,
            "measures": [],
            "series": {"iv30": [], "hv20": []},
        }
    since = latest.metrics_date - dt.timedelta(days=LOOKBACKS[lookback])
    window = [r for r in _metrics_rows(session, u.id, asof) if r.metrics_date >= since]

    def v(value: Decimal | None, label: str) -> dict:
        return (
            ok(value, latest.source, latest.metrics_date)
            if value is not None
            else missing(f"{label} not stored", latest.source, latest.metrics_date)
        )

    diff = (
        ok(latest.iv30 - latest.hv20, latest.source, latest.metrics_date)
        if latest.iv30 is not None and latest.hv20 is not None
        else missing("needs IV30 and HV20 stored", latest.source, latest.metrics_date)
    )
    ratio = (
        ok(
            (latest.iv30 / latest.iv90).quantize(Decimal("0.0001")),
            latest.source,
            latest.metrics_date,
        )
        if latest.iv30 is not None and latest.iv90
        else missing("needs IV30 and IV90 stored", latest.source, latest.metrics_date)
    )
    measures = [
        {"label": "IV 30d ATM", "value": v(latest.iv30, "IV30")},
        {"label": "IV 90d", "value": v(latest.iv90, "IV90")},
        {"label": "HV 20d", "value": v(latest.hv20, "HV20")},
        {"label": "IV - HV", "value": diff},
        {"label": "IV30 / IV90", "value": ratio},
        {"label": "IV rank", "value": _iv_rank_val(session, u.id, asof, "iv_rank")},
        {
            "label": "IV percentile",
            "value": _iv_rank_val(session, u.id, asof, "iv_percentile"),
        },
    ]
    return {
        "status": "ok",
        "reason": None,
        "measures": measures,
        "series": {"iv30": _series(window, "iv30"), "hv20": _series(window, "hv20")},
    }


def _moneyness_smile(
    session: SessionDep,
    underlying_id: int,
    asof: dt.date | None,
    labels: list[str],
    base: dict,
) -> dict:
    """Smile per tenor on the moneyness axis: the stored expiry nearest each tenor."""
    grid = _moneyness_grid(session, underlying_id, asof, base)
    if grid["status"] != "ok":
        return {
            "status": "unavailable",
            "reason": grid.get("reason"),
            "terms": [
                {"label": t, "reason": grid.get("reason"), "points": [], "quotes": []}
                for t in labels
            ],
        }
    days = [int(r[:-1]) for r in grid["rows"]]
    src, as_of = grid["header"]["source"], grid["header"]["as_of"]
    out = []
    for t in labels:
        target = _tenor_months(t) * 30.4375
        if not days or not target:
            out.append(
                {
                    "label": t,
                    "reason": "no stored expiry near this tenor",
                    "points": [],
                    "quotes": [],
                }
            )
            continue
        ri = min(range(len(days)), key=lambda i: abs(days[i] - target))
        points = [
            {"x_label": col, "iv": grid["cells"][ri][j]}
            for j, col in enumerate(grid["cols"])
        ]
        # A quote outside a plausible vol range is a bad print: left out and counted.
        raw = [q for q in grid["quotes"] if q["row"] == ri]
        plausible = [
            q for q in raw if MIN_PLAUSIBLE_IV <= Decimal(q["iv"]) <= MAX_PLAUSIBLE_IV
        ]
        # The fit exists only between its first and last columns. Quotes beyond
        # them are counted, not drawn: no values are invented to reach them.
        fit_lo, fit_hi = _fit_range(grid["cols"])
        within = [q for q in plausible if fit_lo <= float(q["x"]) <= fit_hi]
        outside = len(plausible) - len(within)
        quotes = [
            {"x": str(round(float(q["x"]))), "iv": ok(Decimal(q["iv"]), src, as_of)}
            for q in within
        ]
        out.append(
            {
                "label": t,
                "reason": None,
                "points": points,
                "quotes": quotes,
                "quotes_dropped": len(raw) - len(plausible),
                "quotes_outside_fit": outside,
            }
        )
    return {"status": "ok", "reason": None, "terms": out}


def _fit_range(cols: list[str]) -> tuple[float, float]:
    """Lowest and highest moneyness of the fitted columns, e.g. "80%" ... "120%"."""
    values = [
        float(c.rstrip("%"))
        for c in cols
        if c.rstrip("%").replace(".", "", 1).isdigit()
    ]
    return (min(values), max(values)) if values else (float("-inf"), float("inf"))


# Implied vols outside this band are bad prints, not smile points (1.00 = 100% vol).
MIN_PLAUSIBLE_IV = Decimal("0.01")
MAX_PLAUSIBLE_IV = Decimal("1.00")


@router.get("/{id}/smile", response_model=SmileResponse)
def smile(
    id: str,
    session: SessionDep,
    response: Response,
    terms: str = "3M,1M,6M",
    axis: Literal["delta", "moneyness"] = "delta",
    asof: dt.date | None = None,
) -> dict:
    """Smile per requested tenor: delta buckets, or strike as % of forward."""
    _cache_if_past(response, asof)
    labels = _parse_terms(terms)
    u = resolve_underlying(session, id)
    if u is not None:
        # A searched company's chain and surface load now if they are not stored yet.
        ondemand.ensure("chain", u.id)
    if u is None:
        return {
            "status": "unavailable",
            "reason": f"unknown security {id}",
            "terms": [],
        }
    if axis == "moneyness":
        base = {"header": _header(session, u, asof)}
        return _moneyness_smile(session, u.id, asof, labels, base)
    day = _grid_date(session, u.id, asof)
    if day is None:
        return {
            "status": "unavailable",
            "reason": NO_SNAPSHOT,
            "terms": [
                {"label": t, "reason": NO_SNAPSHOT, "points": []} for t in labels
            ],
        }
    grid_rows = _grid_rows(session, u.id, day)
    out = []
    for t in labels:
        if not any(k[0] == t for k in grid_rows):
            out.append(
                {"label": t, "reason": f"no stored grid for tenor {t}", "points": []}
            )
            continue
        out.append(
            {
                "label": t,
                "reason": None,
                "points": [
                    {"x_label": b, "iv": _iv_cell(grid_rows.get((t, b)))}
                    for b in DELTA_BUCKETS
                ],
            }
        )
    return {"status": "ok", "reason": None, "terms": out}


@router.get("/{id}/skew", response_model=SkewResponse)
def skew(
    id: str,
    session: SessionDep,
    response: Response,
    lookback: Lookback = "1Y",
    asof: dt.date | None = None,
) -> dict:
    """Risk reversals and butterflies: now from the grid, series from metrics."""
    _cache_if_past(response, asof)
    u = resolve_underlying(session, id)
    if u is not None:
        # A searched company's chain and surface load now if they are not stored yet.
        ondemand.ensure("chain", u.id)
    if u is None:
        return {
            "status": "unavailable",
            "reason": f"unknown security {id}",
            "now": [],
            "series": {"rr25": [], "bf25": []},
        }
    day = _grid_date(session, u.id, asof)
    now: list[dict] = []
    if day is not None:
        grid_rows = _grid_rows(session, u.id, day)
        for t in _grid_tenors(grid_rows):
            c25, p25 = grid_rows.get((t, "25C")), grid_rows.get((t, "25P"))
            c10, p10 = grid_rows.get((t, "10C")), grid_rows.get((t, "10P"))
            atm = grid_rows.get((t, "50"))
            rr25 = (
                ok(c25.iv - p25.iv, c25.source, day)
                if c25 and p25
                else missing("needs 25C and 25P stored")
            )
            rr10 = (
                ok(c10.iv - p10.iv, c10.source, day)
                if c10 and p10
                else missing("needs 10C and 10P stored")
            )
            bf25 = (
                ok((c25.iv + p25.iv) / 2 - atm.iv, c25.source, day)
                if c25 and p25 and atm
                else missing("needs 25D wings and ATM stored")
            )
            now.append({"tenor": t, "rr25": rr25, "bf25": bf25, "rr10": rr10})
    latest = _latest_metrics(session, u.id, asof)
    series: dict[str, list[list[str]]] = {"rr25": [], "bf25": []}
    if latest is not None:
        since = latest.metrics_date - dt.timedelta(days=LOOKBACKS[lookback])
        window = [
            r for r in _metrics_rows(session, u.id, asof) if r.metrics_date >= since
        ]
        series = {"rr25": _series(window, "rr25"), "bf25": _series(window, "fly25")}
    if day is None and latest is None:
        return {
            "status": "unavailable",
            "reason": NO_SNAPSHOT,
            "now": [],
            "series": series,
        }
    return {"status": "ok", "reason": None, "now": now, "series": series}


def _surface_inputs(session: SessionDep, surface: VolSurface) -> list[VolSurfaceInput]:
    return list(
        session.scalars(
            select(VolSurfaceInput)
            .where(VolSurfaceInput.surface_id == surface.id)
            .order_by(VolSurfaceInput.expiry)
        ).all()
    )


@router.get("/{id}/forwards", response_model=RowsResponse)
def forwards(
    id: str, session: SessionDep, response: Response, asof: dt.date | None = None
) -> dict:
    """Forward and parity inputs per expiry from the newest stored surface."""
    _cache_if_past(response, asof)
    u = resolve_underlying(session, id)
    if u is not None:
        # A searched company's chain and surface load now if they are not stored yet.
        ondemand.ensure("chain", u.id)
    if u is None:
        return {"status": "unavailable", "reason": f"unknown security {id}", "rows": []}
    surface = _latest_surface(session, u.id, asof)
    if surface is None:
        return {
            "status": "unavailable",
            "reason": "No surface fit stored yet (#108)",
            "rows": [],
        }
    rows = []
    for inp in _surface_inputs(session, surface):
        src, d = inp.source, inp.retrieved_at.date()
        rows.append(
            {
                "expiry": inp.expiry.isoformat(),
                "forward": ok(inp.forward, src, d),
                "parity_residual": ok(inp.parity_residual, src, d)
                if inp.parity_residual is not None
                else missing("parity residual not stored", src, d),
                "strikes_used": len(inp.strikes or []),
                "rate": ok(inp.rate, src, inp.rate_curve_date)
                if inp.rate is not None and inp.rate_curve_date
                else missing("rate not stored", src, d),
                "rate_curve_date": inp.rate_curve_date.isoformat()
                if inp.rate_curve_date
                else None,
                "implied_dividend": ok(inp.implied_dividend, src, d)
                if inp.implied_dividend is not None
                else missing("implied dividend not stored", src, d),
                "borrow": ok(inp.borrow, src, d)
                if inp.borrow is not None
                else missing("borrow not stored", src, d),
            }
        )
    if not rows:
        return {
            "status": "unavailable",
            "reason": "Surface stored without expiry inputs",
            "rows": [],
        }
    return {"status": "ok", "reason": None, "rows": rows}


def _amount_val(amount: Any, src: str, d: dt.date) -> dict:
    if amount is None:
        return missing("amount not stored", src, d)
    try:
        return ok(Decimal(str(amount)), src, d)
    except ArithmeticError:
        return missing("stored amount is not a decimal", src, d)


@router.get("/{id}/dividends", response_model=DividendsResponse)
def dividends(
    id: str, session: SessionDep, response: Response, asof: dt.date | None = None
) -> dict:
    """Discrete dividend schedule per expiry, as stored, with the implied yield."""
    _cache_if_past(response, asof)
    u = resolve_underlying(session, id)
    if u is not None:
        # A searched company's chain and surface load now if they are not stored yet.
        ondemand.ensure("chain", u.id)
    if u is None:
        return {"status": "unavailable", "reason": f"unknown security {id}", "rows": []}
    surface = _latest_surface(session, u.id, asof)
    if surface is None:
        return {
            "status": "unavailable",
            "reason": "No surface fit stored yet (#108)",
            "rows": [],
        }
    rows = []
    for inp in _surface_inputs(session, surface):
        src, d = inp.source, inp.retrieved_at.date()
        entries = []
        schedule: Any = (
            inp.dividend_schedule if isinstance(inp.dividend_schedule, list) else []
        )
        for e in schedule:
            if not isinstance(e, dict) or "ex_date" not in e:
                continue
            amount = e.get("amount")
            entries.append(
                {
                    "ex_date": str(e["ex_date"]),
                    "amount": _amount_val(amount, e.get("source") or src, d),
                    "kind": e.get("kind"),
                    "source": e.get("source") or src,
                }
            )
        rows.append(
            {
                "expiry": inp.expiry.isoformat(),
                "implied_yield": ok(inp.implied_dividend, src, d)
                if inp.implied_dividend is not None
                else missing("implied yield not stored", src, d),
                "entries": entries,
            }
        )
    if not rows:
        return {
            "status": "unavailable",
            "reason": "Surface stored without expiry inputs",
            "rows": [],
        }
    return {"status": "ok", "reason": None, "rows": rows}


@router.get("/{id}/prices", response_model=PricesResponse)
def prices(
    id: str,
    session: SessionDep,
    response: Response,
    expiry: dt.date,
    asof: dt.date | None = None,
) -> dict:
    """Stored contract prices for one expiry from the newest snapshot (max 2,000)."""
    _cache_if_past(response, asof)
    u = resolve_underlying(session, id)
    if u is not None:
        # A searched company's chain and surface load now if they are not stored yet.
        ondemand.ensure("chain", u.id)
    if u is None:
        return {
            "status": "unavailable",
            "reason": f"unknown security {id}",
            "rows": [],
            "as_of": None,
        }
    stmt = select(func.max(OptionChainSnapshot.snapshot_ts)).where(
        OptionChainSnapshot.underlying_id == u.id
    )
    end = _end_of(asof)
    if end is not None:
        stmt = stmt.where(OptionChainSnapshot.snapshot_ts < end)
    last_ts = session.scalar(stmt)
    if last_ts is None:
        return {
            "status": "unavailable",
            "reason": NO_SNAPSHOT,
            "rows": [],
            "as_of": None,
        }
    pairs = session.execute(
        select(OptionChainSnapshot, OptionContract)
        .join(
            OptionContract,
            OptionContract.instrument_id == OptionChainSnapshot.contract_id,
        )
        .where(
            OptionChainSnapshot.underlying_id == u.id,
            OptionChainSnapshot.snapshot_ts == last_ts,
            OptionContract.expiry == expiry,
        )
        .order_by(OptionContract.strike, OptionContract.right)
        .limit(QUOTE_MAX)
    ).all()
    if not pairs:
        return {
            "status": "unavailable",
            "reason": f"no chain snapshot stored for {expiry.isoformat()}",
            "rows": [],
            "as_of": last_ts.isoformat(),
        }
    rows = [_price_row(snap, c, last_ts) for snap, c in pairs]
    return {"status": "ok", "reason": None, "rows": rows, "as_of": last_ts.isoformat()}


def _price_row(
    snap: OptionChainSnapshot, c: OptionContract, last_ts: dt.datetime
) -> dict:
    src = snap.source
    mid, reject = quote_reason(snap.bid, snap.ask)

    def val(v: Any, name: str) -> dict:
        return (
            ok(v, src, last_ts)
            if v is not None
            else missing(f"{name} not stored", src, last_ts)
        )

    return {
        "label": f"{format(c.strike.normalize(), 'f')}{c.right}",
        "bid": val(snap.bid, "bid"),
        "ask": val(snap.ask, "ask"),
        "mid": ok(mid, src, last_ts)
        if mid is not None
        else missing("no two-sided quote", src, last_ts),
        "last": val(snap.last, "last"),
        "volume": val(snap.volume, "volume"),
        "open_interest": val(snap.open_interest, "open interest"),
        "quote_status": ok(f"rejected: {reject}" if reject else "ok", src, last_ts),
    }


@router.get("/{id}/expected-move", response_model=ExpectedMoveResponse)
def expected_move(
    id: str, session: SessionDep, response: Response, asof: dt.date | None = None
) -> dict:
    """Expected move per expiry, as stored with the latest metrics."""
    _cache_if_past(response, asof)
    u = resolve_underlying(session, id)
    if u is not None:
        # A searched company's chain and surface load now if they are not stored yet.
        ondemand.ensure("chain", u.id)
    if u is None:
        return {"status": "unavailable", "reason": f"unknown security {id}", "rows": []}
    m = _latest_metrics(session, u.id, asof)
    if m is None:
        return {"status": "unavailable", "reason": NO_METRICS, "rows": []}
    if not isinstance(m.expected_move, list):
        return {
            "status": "unavailable",
            "reason": "no expected move stored",
            "rows": [],
        }
    rows = []
    for item in m.expected_move:
        if not isinstance(item, dict) or "expiry" not in item:
            continue
        pct, absolute = item.get("move_pct"), item.get("move_abs")
        rows.append(
            {
                "expiry": str(item["expiry"]),
                "move_pct": ok(pct, m.source, m.metrics_date)
                if pct is not None
                else missing("move not stored", m.source, m.metrics_date),
                "move_abs": ok(absolute, m.source, m.metrics_date)
                if absolute is not None
                else missing("move not stored", m.source, m.metrics_date),
            }
        )
    if not rows:
        return {
            "status": "unavailable",
            "reason": "no expected move stored",
            "rows": [],
        }
    return {"status": "ok", "reason": None, "rows": rows}


@router.get("/{id}/dates", response_model=DatesResponse)
def dates(id: str, session: SessionDep, response: Response) -> dict:
    """Dates with a stored snapshot, newest first."""
    u = resolve_underlying(session, id)
    if u is not None:
        # A searched company's chain and surface load now if they are not stored yet.
        ondemand.ensure("chain", u.id)
    if u is None:
        return {
            "status": "unavailable",
            "reason": f"unknown security {id}",
            "dates": [],
        }
    grid_days = set(
        session.scalars(
            select(VolGridDaily.grid_date)
            .where(VolGridDaily.underlying_id == u.id)
            .distinct()
        ).all()
    )
    metric_days = set(
        session.scalars(
            select(VolMetricsDaily.metrics_date)
            .where(VolMetricsDaily.underlying_id == u.id)
            .distinct()
        ).all()
    )
    days = sorted(grid_days | metric_days, reverse=True)
    if not days:
        return {"status": "unavailable", "reason": NO_SNAPSHOT, "dates": []}
    return {"status": "ok", "reason": None, "dates": [d.isoformat() for d in days]}
