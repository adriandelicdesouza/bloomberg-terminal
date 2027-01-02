"""Unified portfolio, security, and macro catalyst calendar (#775).

Aggregates strictly stored Postgres data across five categories:
1. Option expiries for held positions and watchlist underlyings
2. FOMC meeting dates and venue-blended rate probabilities
3. Prediction-market close deadlines
4. Ex-dividend & corporate action dates (ledger + stored surface schedules)
5. Recent SEC filings (with #748 restatement flags) & estimated cadence windows

Never fabricates unconfirmed dates. Projected next filing windows are tagged
``confidence="estimated"`` and ``flags=["ESTIMATED"]``. All date-difference and
financial calculations stay in Python; the browser only displays and navigates.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api import sec_restatements
from app.api.db.models_econ import FomcProbability, PredMarket
from app.api.db.models_market import VolSurface, VolSurfaceInput
from app.api.db.models_pf import Account, CorporateAction, WatchlistItem
from app.api.db.models_ref import Instrument, InstrumentIdentifier, OptionContract
from app.api.db.models_source import Filing
from app.api.deps import SessionDep, iso
from app.api.option_greeks import pin_warning
from app.api.option_marks import _underlying_spot
from app.api.routers.pf import overview
from app.api.routers.pred import GAP_PTS, VENUES

router = APIRouter(prefix="/api/markets", tags=["markets"])

_TZ = ZoneInfo("America/Toronto")
_WINDOWS: dict[str, int] = {"7d": 7, "30d": 30, "90d": 90}
_PERIODIC_CANONICAL = frozenset({"10-K", "10-Q"})

Scope = Literal["all", "port", "wl", "macro"]
Window = Literal["7d", "30d", "90d"]
Category = Literal["option_expiry", "fomc", "pred", "dividend", "filing"]

_CATEGORY_LABELS: dict[Category, str] = {
    "option_expiry": "Option Expiries",
    "fomc": "FOMC Meetings",
    "pred": "Prediction Closes",
    "dividend": "Dividends & Corp Actions",
    "filing": "SEC Filings",
}
_CATEGORY_ORDER: dict[Category, int] = {
    "option_expiry": 0,
    "fomc": 1,
    "pred": 2,
    "dividend": 3,
    "filing": 4,
}


class CalendarEvent(BaseModel):
    id: str
    event_date: str
    days_to_event: int
    category: Category
    scope_tags: list[str]
    symbol: str | None = None
    title: str
    detail: str
    confidence: Literal["confirmed", "estimated"]
    flags: list[str]
    target_command: str
    linked_code: str | None = None
    source: str
    as_of: str


class CategoryStatus(BaseModel):
    category: Category
    label: str
    status: Literal["ok", "empty", "unavailable"]
    count: int
    reason: str | None = None


class CalendarResponse(BaseModel):
    status: Literal["ok", "unavailable"]
    reason: str | None = None
    scope: Scope
    window: Window
    as_of_date: str
    window_start: str
    window_end: str
    events: list[CalendarEvent]
    categories: list[CategoryStatus]


def _today() -> dt.date:
    return dt.datetime.now(_TZ).date()


def _to_toronto_date(ts: dt.datetime) -> dt.date:
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=dt.UTC)
    return ts.astimezone(_TZ).date()


def _fmt_pct(val: Decimal | None) -> str:
    if val is None:
        return "n/a"
    return f"{(val * Decimal('100')).quantize(Decimal('0.1'))}%"


def _load_universe(
    session: Session, account: str
) -> tuple[list[dict[str, Any]], set[int], set[int], dict[int, Instrument]]:
    """Return (held_positions, port_ids, watchlist_ids, instruments_by_id)."""
    acct = session.scalar(select(Account).where(Account.name == account))
    ov = overview(session, account) if acct is not None else {"status": "unavailable"}
    positions: list[dict[str, Any]] = (
        ov.get("positions", []) if ov.get("status") != "unavailable" else []
    )
    direct_port_ids = {int(p["instrument_id"]) for p in positions}
    wl_ids = set(session.scalars(select(WatchlistItem.instrument_id)).all())

    # Resolve option underlyings for held options so portfolio scope also sees
    # dividends and filings on the underlying equities.
    held_option_contracts: dict[int, OptionContract] = {}
    if direct_port_ids:
        for oc in session.scalars(
            select(OptionContract).where(
                OptionContract.instrument_id.in_(direct_port_ids)
            )
        ):
            held_option_contracts[oc.instrument_id] = oc

    port_inst_ids = set(direct_port_ids) | {
        oc.underlying_instrument_id for oc in held_option_contracts.values()
    }
    all_ids = port_inst_ids | wl_ids
    instruments = (
        {
            i.id: i
            for i in session.scalars(
                select(Instrument).where(Instrument.id.in_(all_ids))
            )
        }
        if all_ids
        else {}
    )
    return positions, port_inst_ids, wl_ids, instruments


def _option_events(
    session: Session,
    *,
    scope: Scope,
    window: Window,
    today: dt.date,
    window_end: dt.date,
    positions: list[dict[str, Any]],
    port_inst_ids: set[int],
    wl_ids: set[int],
    instruments: dict[int, Instrument],
) -> tuple[list[CalendarEvent], CategoryStatus]:
    cat: Category = "option_expiry"
    if scope == "macro":
        return [], CategoryStatus(
            category=cat,
            label=_CATEGORY_LABELS[cat],
            status="empty",
            count=0,
            reason="excluded by scope=macro",
        )

    events: list[CalendarEvent] = []
    held_by_id = {int(p["instrument_id"]): p for p in positions}
    held_option_ids = [
        iid
        for iid in held_by_id
        if instruments.get(iid) and instruments[iid].kind == "option"
    ]

    if scope in ("all", "port") and held_option_ids:
        contracts = session.scalars(
            select(OptionContract).where(
                OptionContract.instrument_id.in_(held_option_ids),
                OptionContract.expiry.between(today, window_end),
            )
        ).all()
        und_ids = {c.underlying_instrument_id for c in contracts}
        und_map = {
            i.id: i
            for i in session.scalars(
                select(Instrument).where(Instrument.id.in_(und_ids))
            )
        }
        for oc in contracts:
            pos = held_by_id[oc.instrument_id]
            opt_inst = instruments[oc.instrument_id]
            und = und_map.get(oc.underlying_instrument_id)
            und_sym = und.display_symbol if und else opt_inst.display_symbol
            dte = (oc.expiry - today).days
            direction = str(pos.get("direction", "")).lower()
            qty = str(pos.get("quantity", ""))
            spot = _underlying_spot(session, oc.underlying_instrument_id, today)

            flags: list[str] = []
            if spot is not None:
                spot_d = Decimal(repr(spot))
                itm = spot_d > oc.strike if oc.right == "C" else spot_d < oc.strike
                atm = spot_d == oc.strike
                moneyness = "ATM" if atm else ("ITM" if itm else "OTM")
                flags.append(moneyness)
                pin = pin_warning(spot_d, oc.strike, oc.right, dte)
                if pin and pin[0] == "pin":
                    flags.append("PIN_RISK")
                if itm:
                    flags.append(
                        "AUTO_EXERCISE" if direction == "long" else "ASSIGNMENT_RISK"
                    )
                detail = (
                    f"{direction.upper()} {qty} · {moneyness} "
                    f"(spot {spot_d:.2f} vs {oc.strike:.2f}{oc.right})"
                )
                if pin:
                    detail = f"{detail} · {pin[1]}"
            else:
                flags.append("NO_SPOT")
                detail = (
                    f"{direction.upper()} {qty} · strike {oc.strike:.2f}{oc.right} · "
                    "underlying spot unavailable"
                )

            scope_tags = ["port"]
            if oc.underlying_instrument_id in wl_ids:
                scope_tags.append("wl")

            events.append(
                CalendarEvent(
                    id=f"opt-pos-{oc.instrument_id}",
                    event_date=oc.expiry.isoformat(),
                    days_to_event=dte,
                    category=cat,
                    scope_tags=scope_tags,
                    symbol=und_sym,
                    title=f"{opt_inst.display_symbol} option expiry",
                    detail=detail,
                    confidence="confirmed",
                    flags=flags,
                    target_command=f"{und_sym} OPT",
                    linked_code="OPT",
                    source=oc.source,
                    as_of=iso(oc.retrieved_at) or "",
                )
            )

    if scope in ("all", "wl") and wl_ids:
        wl_rows = session.execute(
            select(
                OptionContract.underlying_instrument_id,
                Instrument.display_symbol,
                OptionContract.expiry,
                func.count(OptionContract.instrument_id),
                func.max(OptionContract.retrieved_at),
            )
            .join(Instrument, Instrument.id == OptionContract.underlying_instrument_id)
            .where(
                OptionContract.underlying_instrument_id.in_(wl_ids),
                OptionContract.expiry.between(today, window_end),
            )
            .group_by(
                OptionContract.underlying_instrument_id,
                Instrument.display_symbol,
                OptionContract.expiry,
            )
        ).all()
        for uid, sym, exp, cnt, max_ret in wl_rows:
            dte = (exp - today).days
            scope_tags = ["wl"]
            if uid in port_inst_ids:
                scope_tags.insert(0, "port")
            events.append(
                CalendarEvent(
                    id=f"opt-wl-{uid}-{exp.isoformat()}",
                    event_date=exp.isoformat(),
                    days_to_event=dte,
                    category=cat,
                    scope_tags=scope_tags,
                    symbol=sym,
                    title=f"{sym} watchlist options expiry",
                    detail=f"{int(cnt)} listed contracts expiring",
                    confidence="confirmed",
                    flags=["WATCHLIST"],
                    target_command=f"{sym} OPT",
                    linked_code="OPT",
                    source="ref.option_contracts",
                    as_of=iso(max_ret) or "",
                )
            )

    if events:
        return events, CategoryStatus(
            category=cat, label=_CATEGORY_LABELS[cat], status="ok", count=len(events)
        )
    if scope == "port" and not held_option_ids:
        reason = (
            "no held option positions in portfolio"
            if positions
            else "no active portfolio holdings"
        )
        return [], CategoryStatus(
            category=cat,
            label=_CATEGORY_LABELS[cat],
            status="empty",
            count=0,
            reason=reason,
        )
    if scope == "wl" and not wl_ids:
        return [], CategoryStatus(
            category=cat,
            label=_CATEGORY_LABELS[cat],
            status="empty",
            count=0,
            reason="watchlist is empty",
        )
    has_any = session.scalar(select(OptionContract.instrument_id).limit(1)) is not None
    return [], CategoryStatus(
        category=cat,
        label=_CATEGORY_LABELS[cat],
        status="empty" if has_any else "unavailable",
        count=0,
        reason=(
            f"no option expiries in {window} window"
            if has_any
            else "no option contracts stored in ref.option_contracts"
        ),
    )


def _fomc_events(
    session: Session,
    *,
    scope: Scope,
    window: Window,
    today: dt.date,
    window_end: dt.date,
) -> tuple[list[CalendarEvent], CategoryStatus]:
    cat: Category = "fomc"
    if scope in ("port", "wl"):
        return [], CategoryStatus(
            category=cat,
            label=_CATEGORY_LABELS[cat],
            status="empty",
            count=0,
            reason=f"excluded by scope={scope}",
        )

    all_rows = session.scalars(
        select(FomcProbability).order_by(
            FomcProbability.meeting_date,
            FomcProbability.source,
            FomcProbability.ts.desc(),
        )
    ).all()
    if not all_rows:
        return [], CategoryStatus(
            category=cat,
            label=_CATEGORY_LABELS[cat],
            status="unavailable",
            count=0,
            reason="no FOMC probabilities stored in econ.fomc_probabilities",
        )

    per: dict[dt.date, dict[str, FomcProbability]] = {}
    for r in all_rows:
        if today <= r.meeting_date <= window_end:
            per.setdefault(r.meeting_date, {}).setdefault(r.source.lower(), r)

    events: list[CalendarEvent] = []
    for meeting, by_src in sorted(per.items()):
        dte = (meeting - today).days

        def _mean(
            attr: str, rows_by_src: dict[str, FomcProbability] = by_src
        ) -> Decimal | None:
            vals = [
                getattr(row, attr)
                for row in rows_by_src.values()
                if getattr(row, attr) is not None
            ]
            return sum(vals, Decimal(0)) / len(vals) if vals else None

        p_cut = _mean("p_cut")
        p_hold = _mean("p_hold")
        p_hike = _mean("p_hike")
        implied = _mean("implied_rate")

        cuts = [by_src[v].p_cut for v in by_src if by_src[v].p_cut is not None]
        flags: list[str] = []
        gap_note = ""
        if len(cuts) >= 2:
            gap_pts = (max(cuts) - min(cuts)) * Decimal("100")
            if gap_pts > GAP_PTS:
                flags.append("GAP")
                gap_note = f" · venue gap {gap_pts.quantize(Decimal('0.1'))} pts"

        parts = [
            f"Cut {_fmt_pct(p_cut)}",
            f"Hold {_fmt_pct(p_hold)}",
            f"Hike {_fmt_pct(p_hike)}",
        ]
        if implied is not None:
            parts.append(f"Imp {implied.quantize(Decimal('0.01'))}%")
        venues_present = [v for v in VENUES if v in by_src] or sorted(by_src)
        as_of_ts = max(r.retrieved_at for r in by_src.values())
        events.append(
            CalendarEvent(
                id=f"fomc-{meeting.isoformat()}",
                event_date=meeting.isoformat(),
                days_to_event=dte,
                category=cat,
                scope_tags=["macro"],
                symbol="FOMC",
                title=f"FOMC rate decision ({meeting.isoformat()})",
                detail=" · ".join(parts) + gap_note,
                confidence="confirmed",
                flags=flags,
                target_command="WIRP",
                linked_code="WIRP",
                source=",".join(venues_present),
                as_of=iso(as_of_ts) or "",
            )
        )

    if not events:
        return [], CategoryStatus(
            category=cat,
            label=_CATEGORY_LABELS[cat],
            status="empty",
            count=0,
            reason=f"no FOMC meetings in {window} window",
        )
    return events, CategoryStatus(
        category=cat, label=_CATEGORY_LABELS[cat], status="ok", count=len(events)
    )


def _pred_events(
    session: Session,
    *,
    scope: Scope,
    window: Window,
    today: dt.date,
    window_end: dt.date,
) -> tuple[list[CalendarEvent], CategoryStatus]:
    cat: Category = "pred"
    if scope in ("port", "wl"):
        return [], CategoryStatus(
            category=cat,
            label=_CATEGORY_LABELS[cat],
            status="empty",
            count=0,
            reason=f"excluded by scope={scope}",
        )

    markets = session.scalars(
        select(PredMarket)
        .where(PredMarket.close_time.is_not(None))
        .order_by(PredMarket.close_time, PredMarket.id)
    ).all()
    if not markets:
        return [], CategoryStatus(
            category=cat,
            label=_CATEGORY_LABELS[cat],
            status="unavailable",
            count=0,
            reason="no prediction-market close deadlines stored in econ.pred_markets",
        )

    events: list[CalendarEvent] = []
    for m in markets:
        if m.close_time is None:
            continue
        close_date = _to_toronto_date(m.close_time)
        if not (today <= close_date <= window_end):
            continue
        dte = (close_date - today).days
        flags = [m.venue.upper()]
        if m.linked_code:
            flags.append(m.linked_code)
        detail_parts = [m.venue.capitalize()]
        if m.event:
            detail_parts.append(m.event)
        if m.linked_code:
            detail_parts.append(f"linked {m.linked_code}")
        events.append(
            CalendarEvent(
                id=f"pred-{m.id}",
                event_date=close_date.isoformat(),
                days_to_event=dte,
                category=cat,
                scope_tags=["macro"],
                symbol=m.linked_code or "PRED",
                title=m.title,
                detail=" · ".join(detail_parts),
                confidence="confirmed",
                flags=flags,
                target_command="PRED",
                linked_code=m.linked_code or "PRED",
                source=m.source,
                as_of=iso(m.retrieved_at) or "",
            )
        )

    if not events:
        return [], CategoryStatus(
            category=cat,
            label=_CATEGORY_LABELS[cat],
            status="empty",
            count=0,
            reason=f"no prediction-market close deadlines in {window} window",
        )
    return events, CategoryStatus(
        category=cat, label=_CATEGORY_LABELS[cat], status="ok", count=len(events)
    )


def _dividend_events(
    session: Session,
    *,
    scope: Scope,
    window: Window,
    today: dt.date,
    window_end: dt.date,
    port_inst_ids: set[int],
    wl_ids: set[int],
) -> tuple[list[CalendarEvent], CategoryStatus]:
    cat: Category = "dividend"
    if scope == "macro":
        return [], CategoryStatus(
            category=cat,
            label=_CATEGORY_LABELS[cat],
            status="empty",
            count=0,
            reason="excluded by scope=macro",
        )

    filter_ids: set[int] | None = None
    if scope == "port":
        filter_ids = port_inst_ids
    elif scope == "wl":
        filter_ids = wl_ids

    if filter_ids is not None and not filter_ids:
        reason = (
            "no active portfolio holdings" if scope == "port" else "watchlist is empty"
        )
        return [], CategoryStatus(
            category=cat,
            label=_CATEGORY_LABELS[cat],
            status="empty",
            count=0,
            reason=reason,
        )

    events: list[CalendarEvent] = []
    seen_div_keys: set[tuple[int, dt.date]] = set()

    ca_stmt = (
        select(CorporateAction, Instrument)
        .join(Instrument, Instrument.id == CorporateAction.instrument_id)
        .where(CorporateAction.ex_date.between(today, window_end))
        .order_by(CorporateAction.ex_date, CorporateAction.id)
    )
    if filter_ids is not None:
        ca_stmt = ca_stmt.where(CorporateAction.instrument_id.in_(filter_ids))

    for ca, inst in session.execute(ca_stmt).all():
        seen_div_keys.add((ca.instrument_id, ca.ex_date))
        dte = (ca.ex_date - today).days
        scope_tags: list[str] = []
        if ca.instrument_id in port_inst_ids:
            scope_tags.append("port")
        if ca.instrument_id in wl_ids:
            scope_tags.append("wl")
        if not scope_tags:
            scope_tags.append("market")

        if ca.kind == "cash_dividend":
            amt = format(ca.amount.normalize(), "f") if ca.amount is not None else "n/a"
            detail = f"Cash dividend {amt} {ca.currency or ''}".strip()
            title = f"{inst.display_symbol} ex-dividend"
        elif ca.kind == "split":
            ratio = format(ca.ratio.normalize(), "f") if ca.ratio is not None else "n/a"
            detail = f"Split ratio {ratio}"
            title = f"{inst.display_symbol} split"
        elif ca.kind == "stock_dividend":
            ratio = format(ca.ratio.normalize(), "f") if ca.ratio is not None else "n/a"
            detail = f"Stock dividend ratio {ratio}"
            title = f"{inst.display_symbol} stock dividend"
        else:
            detail = ca.kind.replace("_", " ")
            title = f"{inst.display_symbol} {detail}"

        if ca.pay_date is not None:
            detail = f"{detail} · pay {ca.pay_date.isoformat()}"

        events.append(
            CalendarEvent(
                id=f"ca-{ca.id}",
                event_date=ca.ex_date.isoformat(),
                days_to_event=dte,
                category=cat,
                scope_tags=scope_tags,
                symbol=inst.display_symbol,
                title=title,
                detail=detail,
                confidence="confirmed",
                flags=[ca.kind.upper()],
                target_command=(
                    "PORT"
                    if ca.instrument_id in port_inst_ids
                    else f"{inst.display_symbol} DES"
                ),
                linked_code="PORT" if ca.instrument_id in port_inst_ids else "DES",
                source=ca.source,
                as_of=iso(ca.retrieved_at) or "",
            )
        )

    # Also read discrete dividend schedules from the newest stored VolSurface.
    surf_stmt = select(VolSurface).order_by(
        VolSurface.underlying_id, VolSurface.as_of_ts.desc()
    )
    if filter_ids is not None:
        surf_stmt = surf_stmt.where(VolSurface.underlying_id.in_(filter_ids))
    latest_surfaces: dict[int, VolSurface] = {}
    for surf in session.scalars(surf_stmt):
        latest_surfaces.setdefault(surf.underlying_id, surf)

    if latest_surfaces:
        und_names = {
            i.id: i
            for i in session.scalars(
                select(Instrument).where(Instrument.id.in_(latest_surfaces))
            )
        }
        surf_ids = [s.id for s in latest_surfaces.values()]
        surf_by_id = {s.id: s for s in latest_surfaces.values()}
        inputs = session.scalars(
            select(VolSurfaceInput).where(VolSurfaceInput.surface_id.in_(surf_ids))
        ).all()
        for inp in inputs:
            surf = surf_by_id.get(inp.surface_id)
            if surf is None or not isinstance(inp.dividend_schedule, list):
                continue
            uid = surf.underlying_id
            inst = und_names.get(uid)
            sym = inst.display_symbol if inst else str(uid)
            for entry in inp.dividend_schedule:
                if not isinstance(entry, dict) or "ex_date" not in entry:
                    continue
                try:
                    ex_d = dt.date.fromisoformat(str(entry["ex_date"]))
                except ValueError:
                    continue
                if not (today <= ex_d <= window_end):
                    continue
                if (uid, ex_d) in seen_div_keys:
                    continue
                seen_div_keys.add((uid, ex_d))
                dte = (ex_d - today).days
                amt = entry.get("amount")
                amt_txt = f"{amt}" if amt is not None else "amount n/a"
                kind_txt = str(entry.get("kind") or "dividend").replace("_", " ")
                scope_tags = []
                if uid in port_inst_ids:
                    scope_tags.append("port")
                if uid in wl_ids:
                    scope_tags.append("wl")
                if not scope_tags:
                    scope_tags.append("market")
                events.append(
                    CalendarEvent(
                        id=f"surf-div-{uid}-{ex_d.isoformat()}",
                        event_date=ex_d.isoformat(),
                        days_to_event=dte,
                        category=cat,
                        scope_tags=scope_tags,
                        symbol=sym,
                        title=f"{sym} ex-dividend (surface schedule)",
                        detail=f"Surface {kind_txt} {amt_txt}",
                        confidence="confirmed",
                        flags=["SURFACE_DIV"],
                        target_command=(
                            "PORT" if uid in port_inst_ids else f"{sym} OPT"
                        ),
                        linked_code="PORT" if uid in port_inst_ids else "OPT",
                        source=str(entry.get("source") or inp.source),
                        as_of=iso(inp.retrieved_at) or "",
                    )
                )

    if events:
        return events, CategoryStatus(
            category=cat, label=_CATEGORY_LABELS[cat], status="ok", count=len(events)
        )
    has_ca = session.scalar(select(CorporateAction.id).limit(1)) is not None
    has_surf_div = (
        session.scalar(
            select(VolSurfaceInput.id)
            .where(VolSurfaceInput.dividend_schedule.is_not(None))
            .limit(1)
        )
        is not None
    )
    has_any = has_ca or has_surf_div
    return [], CategoryStatus(
        category=cat,
        label=_CATEGORY_LABELS[cat],
        status="empty" if has_any else "unavailable",
        count=0,
        reason=(
            f"no ex-dividend or corporate action dates in {window} window"
            if has_any
            else "no corporate actions or surface dividend schedules stored"
        ),
    )


def _cik_symbol_map(
    session: Session, filings: list[Filing]
) -> tuple[dict[int, str], dict[str, tuple[int | None, str]]]:
    """Map instrument_id -> symbol and cik -> (instrument_id, symbol)."""
    inst_ids = {f.instrument_id for f in filings if f.instrument_id is not None}
    inst_syms: dict[int, str] = {}
    if inst_ids:
        for i in session.scalars(select(Instrument).where(Instrument.id.in_(inst_ids))):
            inst_syms[i.id] = i.display_symbol

    ciks = {f.cik for f in filings if f.cik}
    cik_info: dict[str, tuple[int | None, str]] = {}
    for f in filings:
        if f.instrument_id is not None and f.instrument_id in inst_syms:
            cik_info.setdefault(f.cik, (f.instrument_id, inst_syms[f.instrument_id]))

    missing_ciks = [c for c in ciks if c not in cik_info]
    if missing_ciks:
        rows = session.execute(
            select(
                InstrumentIdentifier.value,
                Instrument.id,
                Instrument.display_symbol,
            )
            .join(Instrument, Instrument.id == InstrumentIdentifier.instrument_id)
            .where(
                InstrumentIdentifier.scheme == "cik",
                InstrumentIdentifier.value.in_(missing_ciks),
                InstrumentIdentifier.valid_to.is_(None),
            )
        ).all()
        for cik, iid, sym in rows:
            cik_info.setdefault(cik, (iid, sym))
            inst_syms.setdefault(iid, sym)
    return inst_syms, cik_info


def _estimate_next_filing(
    filings: list[Filing],
) -> tuple[dt.date, int, int, Filing] | None:
    """Estimate (est_date, cadence_days, prior_count, last_filing) from cadence.

    Requires at least 2 distinct-date non-amendment periodic filings (10-K / 10-Q).
    Returns None when cadence cannot be established honestly.
    """
    periodic = sorted(
        (f for f in filings if f.form in _PERIODIC_CANONICAL),
        key=lambda f: f.filed_date,
    )
    by_date: dict[dt.date, Filing] = {}
    for f in periodic:
        by_date[f.filed_date] = f
    seq = list(by_date.values())
    if len(seq) < 2:
        return None

    raw_gaps = [
        (b.filed_date - a.filed_date).days for a, b in zip(seq, seq[1:], strict=False)
    ]
    quarterly_gaps = [g for g in raw_gaps if 60 <= g <= 130]
    annual_gaps = [g for g in raw_gaps if 330 <= g <= 400]
    gaps = quarterly_gaps or annual_gaps
    if not gaps:
        return None
    gaps.sort()
    cadence = gaps[len(gaps) // 2]
    last_f = seq[-1]
    return last_f.filed_date + dt.timedelta(days=cadence), cadence, len(seq), last_f


def _filing_events(
    session: Session,
    *,
    scope: Scope,
    window: Window,
    today: dt.date,
    window_start: dt.date,
    window_end: dt.date,
    port_inst_ids: set[int],
    wl_ids: set[int],
) -> tuple[list[CalendarEvent], CategoryStatus]:
    cat: Category = "filing"
    if scope == "macro":
        return [], CategoryStatus(
            category=cat,
            label=_CATEGORY_LABELS[cat],
            status="empty",
            count=0,
            reason="excluded by scope=macro",
        )

    filter_ids: set[int] | None = None
    if scope == "port":
        filter_ids = port_inst_ids
    elif scope == "wl":
        filter_ids = wl_ids

    if filter_ids is not None and not filter_ids:
        reason = (
            "no active portfolio holdings" if scope == "port" else "watchlist is empty"
        )
        return [], CategoryStatus(
            category=cat,
            label=_CATEGORY_LABELS[cat],
            status="empty",
            count=0,
            reason=reason,
        )

    all_filings = session.scalars(
        select(Filing).order_by(Filing.filed_date.desc(), Filing.id.desc())
    ).all()
    if not all_filings:
        return [], CategoryStatus(
            category=cat,
            label=_CATEGORY_LABELS[cat],
            status="unavailable",
            count=0,
            reason="no SEC filings stored in source.filings",
        )

    inst_syms, cik_info = _cik_symbol_map(session, all_filings)
    by_cik: dict[str, list[Filing]] = {}
    recent_filings: list[tuple[Filing, int | None, str]] = []

    for f in all_filings:
        mapped_iid, mapped_sym = cik_info.get(f.cik, (f.instrument_id, f.cik))
        eff_iid = f.instrument_id if f.instrument_id is not None else mapped_iid
        eff_sym = (
            inst_syms.get(eff_iid) if eff_iid is not None else None
        ) or mapped_sym
        if filter_ids is not None and (eff_iid is None or eff_iid not in filter_ids):
            continue
        by_cik.setdefault(f.cik, []).append(f)
        if window_start <= f.filed_date <= today:
            recent_filings.append((f, eff_iid, eff_sym))

    material_accs_by_cik: dict[str, set[str]] = {}
    for cik in {f.cik for f, _, _ in recent_filings}:
        restatements = sec_restatements.load(session, cik)
        material_accs_by_cik[cik] = {
            r.new_accession for r in restatements if r.material
        }

    events: list[CalendarEvent] = []
    for f, eff_iid, sym in recent_filings:
        dte = (f.filed_date - today).days
        scope_tags: list[str] = []
        if eff_iid is not None and eff_iid in port_inst_ids:
            scope_tags.append("port")
        if eff_iid is not None and eff_iid in wl_ids:
            scope_tags.append("wl")
        if not scope_tags:
            scope_tags.append("market")

        is_restate = f.accession in material_accs_by_cik.get(f.cik, set())
        flags = [f.form]
        if is_restate:
            flags.append("RESTATEMENT")
        detail = f"Filed {f.form}"
        if f.period_end is not None:
            detail = f"{detail} · period {f.period_end.isoformat()}"
        if is_restate:
            detail = f"{detail} · material XBRL restatement detected"

        events.append(
            CalendarEvent(
                id=f"filing-{f.id}",
                event_date=f.filed_date.isoformat(),
                days_to_event=dte,
                category=cat,
                scope_tags=scope_tags,
                symbol=sym,
                title=f"{sym} {f.form} filed",
                detail=detail,
                confidence="confirmed",
                flags=flags,
                target_command=f"{sym} FILINGS",
                linked_code="FILINGS",
                source=f.source,
                as_of=iso(f.retrieved_at) or "",
            )
        )

    for cik, cik_filings in by_cik.items():
        est = _estimate_next_filing(cik_filings)
        if est is None:
            continue
        est_date, cadence_days, prior_count, last_f = est
        if not (today <= est_date <= window_end):
            continue
        mapped_iid, mapped_sym = cik_info.get(cik, (last_f.instrument_id, cik))
        eff_iid = (
            last_f.instrument_id if last_f.instrument_id is not None else mapped_iid
        )
        sym = (inst_syms.get(eff_iid) if eff_iid is not None else None) or mapped_sym
        scope_tags = []
        if eff_iid is not None and eff_iid in port_inst_ids:
            scope_tags.append("port")
        if eff_iid is not None and eff_iid in wl_ids:
            scope_tags.append("wl")
        if not scope_tags:
            scope_tags.append("market")

        est_lo = (est_date - dt.timedelta(days=7)).isoformat()
        est_hi = (est_date + dt.timedelta(days=7)).isoformat()
        events.append(
            CalendarEvent(
                id=f"filing-est-{cik}-{est_date.isoformat()}",
                event_date=est_date.isoformat(),
                days_to_event=(est_date - today).days,
                category=cat,
                scope_tags=scope_tags,
                symbol=sym,
                title=f"{sym} est. next periodic filing",
                detail=(
                    f"Estimated window {est_lo}..{est_hi} from {prior_count} prior "
                    f"filings ({cadence_days}d median cadence; last {last_f.form} "
                    f"{last_f.filed_date.isoformat()})"
                ),
                confidence="estimated",
                flags=["ESTIMATED"],
                target_command=f"{sym} FILINGS",
                linked_code="FILINGS",
                source=f"SEC cadence ({prior_count} filings)",
                as_of=last_f.filed_date.isoformat(),
            )
        )

    if events:
        return events, CategoryStatus(
            category=cat, label=_CATEGORY_LABELS[cat], status="ok", count=len(events)
        )
    return [], CategoryStatus(
        category=cat,
        label=_CATEGORY_LABELS[cat],
        status="empty",
        count=0,
        reason=f"no recent or projected SEC filings in {window} window",
    )


@router.get("/calendar", response_model=CalendarResponse)
def calendar(
    session: SessionDep,
    scope: Scope = "all",
    window: Window = "30d",
    account: str = "MAIN",
) -> CalendarResponse:
    """Aggregate upcoming and recent catalysts from stored Postgres tables."""
    today = _today()
    days = _WINDOWS[window]
    window_start = today - dt.timedelta(days=days)
    window_end = today + dt.timedelta(days=days)

    positions, port_inst_ids, wl_ids, instruments = _load_universe(session, account)

    opt_ev, opt_st = _option_events(
        session,
        scope=scope,
        window=window,
        today=today,
        window_end=window_end,
        positions=positions,
        port_inst_ids=port_inst_ids,
        wl_ids=wl_ids,
        instruments=instruments,
    )
    fomc_ev, fomc_st = _fomc_events(
        session, scope=scope, window=window, today=today, window_end=window_end
    )
    pred_ev, pred_st = _pred_events(
        session, scope=scope, window=window, today=today, window_end=window_end
    )
    div_ev, div_st = _dividend_events(
        session,
        scope=scope,
        window=window,
        today=today,
        window_end=window_end,
        port_inst_ids=port_inst_ids,
        wl_ids=wl_ids,
    )
    fil_ev, fil_st = _filing_events(
        session,
        scope=scope,
        window=window,
        today=today,
        window_start=window_start,
        window_end=window_end,
        port_inst_ids=port_inst_ids,
        wl_ids=wl_ids,
    )

    events = [*opt_ev, *fomc_ev, *pred_ev, *div_ev, *fil_ev]
    events.sort(
        key=lambda e: (
            e.event_date,
            _CATEGORY_ORDER[e.category],
            e.symbol or "",
            e.title,
            e.id,
        )
    )
    return CalendarResponse(
        status="ok",
        reason=None,
        scope=scope,
        window=window,
        as_of_date=today.isoformat(),
        window_start=window_start.isoformat(),
        window_end=window_end.isoformat(),
        events=events,
        categories=[opt_st, fomc_st, pred_st, div_st, fil_st],
    )
