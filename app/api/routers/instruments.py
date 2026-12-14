"""Instrument reference routes (#112).

Each stored instrument keeps the ``source`` that supplied it. A POST must name
one. Nothing is guessed: unknown fields stay null.
"""

from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from platform_data.zero_curve import bootstrap as bootstrap_zero_curve
from platform_data.zero_curve import zero_rate
from portfolio.bonds import DAY_COUNTS, BondPricer
from portfolio.bonds import BondTerms as PortfolioBondTerms
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.cik import SEC_SOURCE, resolve_cik, stored_cik
from app.api.db.models_market import FxDaily, PriceDaily, QuoteSnapshot, YieldCurve
from app.api.db.models_ref import (
    BondTerms,
    Currency,
    Exchange,
    FxPair,
    Instrument,
    OptionContract,
)
from app.api.deps import SessionDep, iso, money, not_found
from app.api.val import Val, ok_val, unavailable_val
from app.worker import ondemand

router = APIRouter(prefix="/api/instruments", tags=["instruments"])


class BondTermsIn(BaseModel):
    issuer: str = Field(min_length=1)
    coupon_rate: Decimal
    coupon_frequency: Literal[1, 2, 4, 12] = 2
    day_count: Literal["ACT/ACT", "30/360", "ACT/360", "ACT/365"] = "30/360"
    issue_date: dt.date
    maturity_date: dt.date
    face: Decimal = Field(default=Decimal("100"), gt=0)
    currency: str = Field(default="USD", min_length=3, max_length=3)
    callable: bool = False
    credit_spread: Decimal | None = None


class InstrumentIn(BaseModel):
    kind: Literal["equity", "etf", "option", "bond", "fx_pair", "cash"]
    display_symbol: str = Field(min_length=1)
    name: str = Field(min_length=1)
    native_currency: str = Field(default="USD", min_length=3, max_length=3)
    exchange_id: int | None = None
    source: str = Field(min_length=1, description="where this record came from")
    base_currency: str | None = Field(default=None, min_length=3, max_length=3)
    quote_currency: str | None = Field(default=None, min_length=3, max_length=3)
    bond_terms: BondTermsIn | None = None


def _parse_fx_pair(raw: str) -> tuple[str, str] | None:
    """Parse 'EURUSD', 'EUR/USD', 'EUR-USD', or 'EURUSD=X' into ('EUR', 'USD')."""
    s = raw.strip().upper()
    if s.endswith("=X"):
        s = s[:-2]
    s = s.replace("/", "").replace("-", "")
    if len(s) == 6 and s.isalpha() and s[:3] != s[3:]:
        return s[:3], s[3:]
    return None


def _fx_pair_currencies(session: Session, inst: Instrument) -> tuple[str, str] | None:
    fp = session.get(FxPair, inst.id)
    if fp is not None:
        return fp.base_currency, fp.quote_currency
    return _parse_fx_pair(inst.display_symbol)


def _price_bond_from_curve(
    session: Session, bt: BondTerms, on: dt.date | None = None
) -> dict:
    """Price a stored BondTerms row on the latest stored ``ust_par`` zero curve."""
    curve_date = session.scalar(
        select(func.max(YieldCurve.curve_date)).where(YieldCurve.curve_id == "ust_par")
    )
    if curve_date is None:
        return unavailable_val("no stored ust_par yield curve")
    rows = session.scalars(
        select(YieldCurve).where(
            YieldCurve.curve_id == "ust_par", YieldCurve.curve_date == curve_date
        )
    ).all()
    par_percent = {Decimal(r.tenor_months) / Decimal(12): r.yield_pct for r in rows}
    if len(par_percent) < 2:
        return unavailable_val("ust_par yield curve has fewer than two tenors")
    curve_src = rows[0].source
    try:
        zc = bootstrap_zero_curve(par_percent, curve_date, curve_src)
        pricing_on = on or curve_date
        p = BondPricer(zc, zero_rate).price(
            PortfolioBondTerms(
                coupon_rate=bt.coupon_rate,
                coupon_frequency=bt.coupon_frequency,
                day_count=bt.day_count,
                issue_date=bt.issue_date,
                maturity_date=bt.maturity_date,
                credit_spread=bt.credit_spread,
            ),
            pricing_on,
        )
    except ValueError as exc:
        return unavailable_val(str(exc))
    return ok_val(
        {
            "clean": str(p.clean),
            "dirty": str(p.dirty),
            "accrued": str(p.accrued),
            "ytm": str(p.ytm),
            "modified_duration": str(p.modified_duration),
            "convexity": str(p.convexity),
            "dv01": str(p.dv01),
            "labels": sorted(p.labels),
            "flags": sorted(p.flags),
            "curve_date": curve_date.isoformat(),
        },
        f"model_bond:{curve_src}",
        f"{curve_date.isoformat()}T00:00:00Z",
    )


def _fx_daily_latest(
    session: Session, base: str, quote: str
) -> tuple[Decimal, dt.date, str, dt.datetime] | None:
    """Latest rate for base/quote from market.fx_daily (direct or inverse)."""
    row = session.scalars(
        select(FxDaily)
        .where(FxDaily.base == base, FxDaily.quote == quote)
        .order_by(FxDaily.rate_date.desc())
        .limit(1)
    ).first()
    if row is not None:
        return row.rate, row.rate_date, row.source, row.retrieved_at
    inv = session.scalars(
        select(FxDaily)
        .where(FxDaily.base == quote, FxDaily.quote == base)
        .order_by(FxDaily.rate_date.desc())
        .limit(1)
    ).first()
    if inv is not None and inv.rate > 0:
        return Decimal(1) / inv.rate, inv.rate_date, inv.source, inv.retrieved_at
    return None


def _json(i: Instrument) -> dict:
    return {
        "id": i.id,
        "kind": i.kind,
        "display_symbol": i.display_symbol,
        "name": i.name,
        "native_currency": i.native_currency,
        "exchange_id": i.exchange_id,
        "is_active": i.is_active,
        "source": i.source,
        "retrieved_at": iso(i.retrieved_at),
    }


@router.get("")
def list_instruments(
    session: SessionDep,
    q: str | None = None,
    kind: str | None = None,
    limit: int = 200,
    sellable_in: str | None = None,
) -> dict:
    """Browse or search securities. ``q`` matches the ticker or the name (the picker
    on the trade form), and ``kind`` keeps one asset class. When ``sellable_in``
    names an account, only open long positions in that account are returned."""
    held_qty: dict[int, Decimal] | None = None
    if sellable_in is not None:
        from portfolio.ledger import build_ledger

        from app.api.db.models_pf import Account
        from app.api.db.pf_loader import LoaderError, load_events

        acct = session.scalar(select(Account).where(Account.name == sellable_in))
        if acct is None:
            return {"status": "ok", "items": []}
        try:
            events = load_events(session, acct.id)
        except LoaderError:
            return {"status": "ok", "items": []}
        ledger = build_ledger(events)
        held_qty = {
            int(p.instrument): p.quantity
            for p in ledger.positions
            if p.direction == "long" and p.quantity > 0
        }
        if not held_qty:
            return {"status": "ok", "items": []}

    stmt = select(Instrument)
    if held_qty is not None:
        stmt = stmt.where(Instrument.id.in_(list(held_qty.keys())))
    if q:
        tokens = [t for t in q.strip().split() if t]
        for tok in tokens:
            if len(tokens) > 1 and tok.upper() in ("C", "P"):
                stmt = stmt.where(Instrument.name.ilike(f"% {tok}"))
            else:
                pattern = f"%{tok}%"
                stmt = stmt.where(
                    or_(
                        Instrument.display_symbol.ilike(pattern),
                        Instrument.name.ilike(pattern),
                    )
                )
        first = tokens[0].upper() if tokens else ""
        stmt = stmt.order_by(
            (func.upper(Instrument.display_symbol) == first).desc(),
            Instrument.display_symbol.ilike(f"{first}%").desc(),
            Instrument.display_symbol,
            Instrument.id,
        )
    else:
        stmt = stmt.order_by(Instrument.display_symbol, Instrument.id)
    if kind:
        stmt = stmt.where(Instrument.kind == kind)
    rows = session.scalars(stmt.limit(min(max(limit, 1), 1000))).all()
    strips = _strips(session, [i.id for i in rows])
    items = []
    for i in rows:
        item = _json(i)
        item.update(
            strips.get(i.id, {"last": None, "last_date": None, "change_pct": None})
        )
        if held_qty is not None and i.id in held_qty:
            item["held_qty"] = money(held_qty[i.id])
        items.append(item)
    return {"status": "ok", "items": items}


def strip_from_closes(closes: list[tuple[dt.date, Decimal]]) -> dict:
    """Latest close, its date, and the change on the previous stored close.

    ``closes`` is newest first. Null when absent. One bar gives a last price
    and no change: nothing is invented.
    """
    if not closes:
        return {"last": None, "last_date": None, "change_pct": None}
    last_date, last = closes[0]
    change_pct = None
    if len(closes) > 1 and closes[1][1]:
        prev = closes[1][1]
        change_pct = str(((last - prev) / prev * 100).quantize(Decimal("0.01")))
    return {
        "last": str(last),
        "last_date": last_date.isoformat(),
        "change_pct": change_pct,
    }


def _strips(session, ids: list[int]) -> dict[int, dict]:
    """Quote strip per instrument from the last ten days of stored daily closes."""
    if not ids:
        return {}
    rows = session.execute(
        text(
            "SELECT instrument_id, trade_date, close FROM market.prices_daily "
            "WHERE instrument_id = ANY(:ids) AND trade_date >= CURRENT_DATE - 10 "
            "AND close IS NOT NULL ORDER BY instrument_id, trade_date DESC"
        ),
        {"ids": ids},
    ).all()
    by_id: dict[int, list[tuple[dt.date, Decimal]]] = {}
    for iid, d, c in rows:
        by_id.setdefault(iid, []).append((d, Decimal(c)))
    out = {iid: strip_from_closes(closes[:2]) for iid, closes in by_id.items()}
    # Options (and anything without daily bars) take the latest stored quote instead.
    # It has a time, not a trade date, and no previous quote, so there is no change.
    missing = [i for i in ids if i not in out]
    if missing:
        quotes = session.execute(
            text(
                "SELECT DISTINCT ON (instrument_id) instrument_id, ts, last "
                "FROM market.quotes_snapshot WHERE instrument_id = ANY(:ids) "
                "AND last IS NOT NULL ORDER BY instrument_id, ts DESC"
            ),
            {"ids": missing},
        ).all()
        for iid, ts, last in quotes:
            out[iid] = {
                "last": str(Decimal(last)),
                "last_date": ts.date().isoformat(),
                "change_pct": None,
            }
    still_missing = [i for i in ids if i not in out]
    if still_missing:
        chain_quotes = session.execute(
            text(
                "SELECT DISTINCT ON (contract_id) contract_id, snapshot_ts, "
                "COALESCE(last, CASE WHEN bid IS NOT NULL AND ask IS NOT NULL "
                "THEN (bid + ask) / 2 END) AS price "
                "FROM market.option_chain_snapshots "
                "WHERE contract_id = ANY(:ids) "
                "AND (last IS NOT NULL OR (bid IS NOT NULL AND ask IS NOT NULL)) "
                "ORDER BY contract_id, snapshot_ts DESC"
            ),
            {"ids": still_missing},
        ).all()
        for iid, ts, price in chain_quotes:
            if price is not None:
                out[iid] = {
                    "last": str(Decimal(price).quantize(Decimal("0.0001"))),
                    "last_date": ts.date().isoformat(),
                    "change_pct": None,
                }
    return out


class ResolveMatch(BaseModel):
    id: int
    ticker: str
    exchange: str | None
    name: str
    kind: str
    currency: str


class ResolveResponse(BaseModel):
    status: Literal["ok"] = "ok"
    matches: list[ResolveMatch]


class Quote(BaseModel):
    instrument_id: int
    last: str | None
    bid: str | None
    ask: str | None
    bid_size: str | None
    ask_size: str | None
    venue: str | None
    currency: str
    source: str
    # Day fields from the latest stored daily bar. Null when that bar lacks them.
    # The bar's own date and source are in the response envelope.
    change: str | None = None
    change_pct: str | None = None
    open: str | None = None
    high: str | None = None
    low: str | None = None
    volume: str | None = None
    value_traded: str | None = None
    bar_date: str | None = None


def _day_fields(session, inst_id: int) -> dict:
    """Change, OHLC and volume from the last two stored daily bars. Nothing invented."""
    bars = session.scalars(
        select(PriceDaily)
        .where(PriceDaily.instrument_id == inst_id)
        .order_by(PriceDaily.trade_date.desc())
        .limit(2)
    ).all()
    if not bars:
        return {}
    bar = bars[0]
    prev = bars[1].close if len(bars) > 1 else None
    out: dict = {
        "bar_date": bar.trade_date.isoformat(),
        "open": money(bar.open),
        "high": money(bar.high),
        "low": money(bar.low),
        "volume": money(bar.volume),
    }
    if prev is not None and bar.close is not None:
        chg = bar.close - prev
        out["change"] = money(chg)
        out["change_pct"] = money(chg / prev * 100) if prev else None
    if bar.close is not None and bar.volume is not None:
        out["value_traded"] = money(bar.close * bar.volume)
    return out


def _resolve_rows(session, q: str, exch: str | None) -> list[ResolveMatch]:
    stmt = (
        select(Instrument, Exchange.mic)
        .outerjoin(Exchange, Instrument.exchange_id == Exchange.id)
        .where(func.upper(Instrument.display_symbol) == q.strip().upper())
        .order_by(Instrument.id)
    )
    if exch:
        stmt = stmt.where(Exchange.mic == exch.strip().upper())
    return [
        ResolveMatch(
            id=inst.id,
            ticker=inst.display_symbol,
            exchange=mic,
            name=inst.name,
            kind=inst.kind,
            currency=inst.native_currency,
        )
        for inst, mic in session.execute(stmt.limit(50)).all()
    ]


@router.get("/resolve", response_model=ResolveResponse)
def resolve_instrument(
    session: SessionDep,
    q: str = Query(min_length=1, max_length=40),
    exch: str | None = Query(default=None, max_length=8),
) -> ResolveResponse:
    """Exact ticker match, optionally narrowed by exchange MIC. No match is an
    empty list; several matches are all returned so the caller can choose.

    With no stored match and no exchange filter, a ticker that Yahoo can price
    is added once, with its name, currency and source, and returned. A ticker
    Yahoo cannot price stays unmatched.
    """
    matches = _resolve_rows(session, q, exch)
    if not matches and not exch:
        occ_added = _add_occ_option(session, q)
        if occ_added is not None:
            return ResolveResponse(matches=[occ_added])
        cash_added = _add_cash_currency(session, q)
        if cash_added is not None:
            matches = [cash_added]
        else:
            fx_added = _add_fx_pair(session, q)
            if fx_added is not None:
                matches = [fx_added]
            else:
                added = _add_from_yahoo(session, q)
                if added is not None:
                    matches = [added]
    return ResolveResponse(matches=matches)


OCC_RE = re.compile(r"^([A-Z]{1,6})\s*(\d{6})([CP])(\d{8})$")


def parse_occ(q: str) -> tuple[str, dt.date, str, Decimal] | None:
    """Split an OCC option symbol (e.g. ``NVDA270122C00250000``) into root, expiry, right, strike.

    The strike is the 8-digit field in thousandths of a dollar. Returns None for anything else.
    """
    m = OCC_RE.match(q.strip().upper())
    if m is None:
        return None
    root, ymd, right, strike8 = m.groups()
    try:
        expiry = dt.datetime.strptime(ymd, "%y%m%d").date()
    except ValueError:
        return None
    strike = Decimal(int(strike8)) / Decimal(1000)
    if strike <= 0:
        return None
    return root, expiry, right, strike


def _add_occ_option(session: Session, q: str) -> ResolveMatch | None:
    """Create the option and its contract for an OCC symbol whose expiry is not stored yet.

    The contract is built from the symbol alone: no listing check is made against a quote
    source, so its source is recorded as the symbol parse. Quotes stay unavailable until a
    chain snapshot or mark refresh prices it. The underlying must already be a stored equity
    or ETF; the root is never guessed into another asset class.
    """
    parsed = parse_occ(q)
    if parsed is None:
        return None
    root, expiry, right, strike = parsed
    underlying = session.scalar(
        select(Instrument)
        .where(Instrument.kind.in_(["equity", "etf"]), Instrument.display_symbol == root)
        .limit(1)
    )
    if underlying is None:
        return None
    occ = q.strip().upper().replace(" ", "")
    existing = session.scalar(
        select(Instrument).where(
            Instrument.kind == "option", Instrument.display_symbol == occ
        )
    )
    if existing is not None:
        inst = existing
    else:
        inst = Instrument(
            kind="option",
            display_symbol=occ,
            name=f"{root} {expiry.isoformat()} {strike} {right}",
            native_currency=underlying.native_currency,
            exchange_id=underlying.exchange_id,
            source=OCC_PARSE_SOURCE,
        )
        session.add(inst)
        session.flush()
        session.add(
            OptionContract(
                instrument_id=inst.id,
                underlying_instrument_id=underlying.id,
                right=right,
                strike=strike,
                expiry=expiry,
                style="American",
                source=OCC_PARSE_SOURCE,
            )
        )
        session.commit()
        session.refresh(inst)
    return ResolveMatch(
        id=inst.id,
        ticker=inst.display_symbol,
        exchange=None,
        name=inst.name,
        kind=inst.kind,
        currency=inst.native_currency,
    )


OCC_PARSE_SOURCE = "occ_symbol_parse"


def _add_cash_currency(session: Session, q: str) -> ResolveMatch | None:
    ccy = q.strip().upper()
    if len(ccy) != 3 or not ccy.isalpha():
        return None
    if session.get(Currency, ccy) is None:
        return None
    existing = session.scalar(
        select(Instrument)
        .where(
            Instrument.kind == "cash",
            func.upper(Instrument.display_symbol) == ccy,
        )
        .limit(1)
    )
    if existing is not None:
        return ResolveMatch(
            id=existing.id,
            ticker=existing.display_symbol,
            exchange=None,
            name=existing.name,
            kind=existing.kind,
            currency=existing.native_currency,
        )
    inst = Instrument(
        kind="cash",
        display_symbol=ccy,
        name=f"{ccy} Cash",
        native_currency=ccy,
        exchange_id=None,
        source="ref:currencies",
    )
    session.add(inst)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        return None
    session.refresh(inst)
    return ResolveMatch(
        id=inst.id,
        ticker=inst.display_symbol,
        exchange=None,
        name=inst.name,
        kind=inst.kind,
        currency=inst.native_currency,
    )


def _add_fx_pair(session: Session, q: str) -> ResolveMatch | None:
    parsed = _parse_fx_pair(q)
    if parsed is None:
        return None
    base, quote = parsed
    # Check if an FxPair already exists for this base/quote under any symbol.
    existing = session.scalar(
        select(Instrument)
        .join(FxPair, FxPair.instrument_id == Instrument.id)
        .where(FxPair.base_currency == base, FxPair.quote_currency == quote)
        .limit(1)
    )
    if existing is not None:
        return ResolveMatch(
            id=existing.id,
            ticker=existing.display_symbol,
            exchange=None,
            name=existing.name,
            kind=existing.kind,
            currency=existing.native_currency,
        )
    if session.get(Currency, base) is None or session.get(Currency, quote) is None:
        return None
    from platform_data.adapters.yahoo_quote import SOURCE, fetch_quote

    fx_rate = _fx_daily_latest(session, base, quote)
    yahoo_sym = f"{base}{quote}=X"
    live_q = None if fx_rate is not None else fetch_quote(yahoo_sym)
    if fx_rate is None and live_q is None:
        return None
    src = fx_rate[2] if fx_rate is not None else SOURCE
    inst = Instrument(
        kind="fx_pair",
        display_symbol=f"{base}{quote}",
        name=f"{base}/{quote} Spot FX",
        native_currency=quote,
        exchange_id=None,
        source=src,
    )
    session.add(inst)
    try:
        session.flush()
        session.add(
            FxPair(
                instrument_id=inst.id,
                base_currency=base,
                quote_currency=quote,
                source=src,
            )
        )
        session.commit()
    except IntegrityError:
        session.rollback()
        return None
    session.refresh(inst)
    return ResolveMatch(
        id=inst.id,
        ticker=inst.display_symbol,
        exchange=None,
        name=inst.name,
        kind=inst.kind,
        currency=inst.native_currency,
    )


def _add_from_yahoo(session, q: str) -> ResolveMatch | None:
    from platform_data.adapters.yahoo_quote import SOURCE, lookup_security

    found = lookup_security(q)
    if found is None:
        return None
    inst = Instrument(
        kind="equity",
        display_symbol=found.symbol,
        name=found.name,
        native_currency=found.currency or "USD",
        exchange_id=None,
        source=SOURCE,
    )
    session.add(inst)
    try:
        session.commit()
    except IntegrityError as exc:
        # The usual cause: the listing's currency is not in ref.currencies. Say so,
        # rather than report the company as not found.
        session.rollback()
        raise HTTPException(
            422,
            f"{found.symbol} is listed in {inst.native_currency}, which is not in the "
            "platform currency table; it was not added",
        ) from exc
    session.refresh(inst)
    return ResolveMatch(
        id=inst.id,
        ticker=inst.display_symbol,
        exchange=None,
        name=inst.name,
        kind=inst.kind,
        currency=inst.native_currency,
    )


QUOTE_MAX_AGE = dt.timedelta(minutes=20)


def _is_stale(snap: QuoteSnapshot) -> bool:
    ts = snap.ts if snap.ts.tzinfo else snap.ts.replace(tzinfo=dt.UTC)
    return dt.datetime.now(dt.UTC) - ts > QUOTE_MAX_AGE


def quote_symbol(session, inst: Instrument) -> str:
    """The Yahoo symbol for ``inst``: its current ``yahoo`` identifier, as the
    daily price job uses it, else the display symbol. A TSX line such as BBD.B
    is stored as BBD-B.TO."""
    from sqlalchemy import text

    stored = session.execute(
        text(
            "SELECT value FROM ref.instrument_identifiers "
            "WHERE instrument_id = :i AND scheme = 'yahoo' AND valid_to IS NULL "
            "ORDER BY id LIMIT 1"
        ),
        {"i": inst.id},
    ).scalar()
    if stored:
        return stored
    if getattr(inst, "kind", None) == "bond":
        bt = session.get(BondTerms, inst.id)
        src = inst.source
        inst_as_of = iso(inst.retrieved_at)
        if bt is None:
            return ok_val(
                {
                    "name": ok_val(inst.name, src, inst_as_of),
                    "currency": ok_val(inst.native_currency, src, inst_as_of),
                    "sector": ok_val("Fixed Income", src, inst_as_of),
                    "industry": ok_val("Bond", src, inst_as_of),
                    "description": unavailable_val("no bond terms stored"),
                },
                src,
                inst_as_of,
            )
        return ok_val(
            {
                "name": ok_val(inst.name, src, inst_as_of),
                "currency": ok_val(bt.currency, src, inst_as_of),
                "sector": ok_val("Fixed Income", src, inst_as_of),
                "industry": ok_val(bt.issuer, src, inst_as_of),
                "exchange": ok_val("OTC Fixed Income", src, inst_as_of),
                "fiscal_year_end": ok_val(
                    bt.maturity_date.isoformat(), src, inst_as_of
                ),
                "employees": unavailable_val("not applicable to bonds"),
                "description": ok_val(
                    f"{bt.issuer} {bt.coupon_rate * 100:.3f}% due "
                    f"{bt.maturity_date.isoformat()} ({bt.day_count}, "
                    f"{bt.coupon_frequency}x/yr)",
                    src,
                    inst_as_of,
                ),
                "website": unavailable_val("not applicable to bonds"),
            },
            src,
            inst_as_of,
        )
    if getattr(inst, "kind", None) == "fx_pair":
        parsed = _parse_fx_pair(inst.display_symbol)
        if parsed is not None:
            return f"{parsed[0]}{parsed[1]}=X"
    return inst.display_symbol


def _fill_quote(session, inst: Instrument) -> QuoteSnapshot | None:
    """Fetch a delayed Yahoo quote for ``inst`` and store it. Failure stores nothing."""
    from platform_data.adapters.yahoo_quote import SOURCE, fetch_quote

    q = fetch_quote(quote_symbol(session, inst))
    if q is None or q.last is None:
        return None
    currency = (q.currency or inst.native_currency or "USD")[:3]
    row = QuoteSnapshot(
        instrument_id=inst.id,
        ts=q.fetched_at,
        last=q.last,
        bid=None,
        ask=None,
        bid_size=None,
        ask_size=None,
        venue=None,
        currency=currency,
        source=SOURCE,
    )
    session.add(row)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        return None
    return row


@router.get("/{ref}/quote", response_model=Val[Quote])
def instrument_quote(ref: str, session: SessionDep) -> dict:
    """Latest stored quote snapshot. There is no approved real-time source
    yet (#74), so with no snapshot the answer is unavailable, not zero.

    ``ref`` is an instrument id, or a ticker that must match one instrument.
    """
    if ref.isdigit():
        inst = session.get(Instrument, int(ref))
        if inst is None:
            raise not_found(f"instrument {ref}")
    else:
        matches = _resolve_rows(session, ref, None)
        if not matches:
            return unavailable_val(f"No security found for {ref}")
        if len(matches) > 1:
            return unavailable_val(f"Ambiguous {ref}: choose an exchange")
        inst = session.get(Instrument, matches[0].id)
    snap = session.scalars(
        select(QuoteSnapshot)
        .where(QuoteSnapshot.instrument_id == inst.id)
        .order_by(QuoteSnapshot.ts.desc(), QuoteSnapshot.id.desc())
        .limit(1)
    ).first()
    if snap is None or _is_stale(snap):
        fetched = _fill_quote(session, inst)
        if fetched is not None:
            snap = fetched
    if snap is None and inst.kind == "fx_pair":
        pair = _fx_pair_currencies(session, inst)
        if pair is not None:
            latest_fx = _fx_daily_latest(session, pair[0], pair[1])
            if latest_fx is not None:
                rate, rate_date, fx_source, retrieved_at = latest_fx
                value = Quote(
                    instrument_id=inst.id,
                    last=money(rate),
                    bid=None,
                    ask=None,
                    bid_size=None,
                    ask_size=None,
                    venue=None,
                    currency=pair[1],
                    source=fx_source,
                    **_day_fields(session, inst.id),
                )
                return ok_val(
                    value.model_dump(),
                    fx_source,
                    f"{rate_date.isoformat()}T00:00:00Z",
                )
    if snap is None and inst.kind == "cash":
        value = Quote(
            instrument_id=inst.id,
            last="1.0000",
            bid=None,
            ask=None,
            bid_size=None,
            ask_size=None,
            venue=None,
            currency=inst.native_currency,
            source=inst.source,
            **_day_fields(session, inst.id),
        )
        return ok_val(value.model_dump(), inst.source, iso(inst.retrieved_at))
    if snap is None and inst.kind == "bond":
        bt = session.get(BondTerms, inst.id)
        if bt is not None:
            priced = _price_bond_from_curve(session, bt)
            if priced.get("status") == "ok" and priced.get("value"):
                pv = priced["value"]
                value = Quote(
                    instrument_id=inst.id,
                    last=pv["clean"],
                    bid=None,
                    ask=None,
                    bid_size=None,
                    ask_size=None,
                    venue=None,
                    currency=bt.currency,
                    source=priced["source"],
                    **_day_fields(session, inst.id),
                )
                return ok_val(value.model_dump(), priced["source"], priced["as_of"])
    if snap is None:
        return unavailable_val(
            "no quote stored for this instrument "
            "(source unavailable or symbol not found)"
        )
    value = Quote(
        instrument_id=inst.id,
        last=money(snap.last),
        bid=money(snap.bid),
        ask=money(snap.ask),
        bid_size=money(snap.bid_size),
        ask_size=money(snap.ask_size),
        venue=snap.venue,
        currency=snap.currency,
        source=snap.source,
        **_day_fields(session, inst.id),
    )
    return ok_val(value.model_dump(), snap.source, iso(snap.ts))


def _cik_val(session: Session, inst: Instrument) -> dict:
    cik, problem = resolve_cik(session, inst)
    if cik is None:
        return unavailable_val(problem or "no CIK available")
    _, retrieved = stored_cik(session, inst.id)
    as_of = iso(retrieved) if retrieved else None
    return ok_val(cik, SEC_SOURCE, as_of)


@router.get("/{instrument_id}")
def get_instrument(instrument_id: int, session: SessionDep) -> dict:
    inst = session.get(Instrument, instrument_id)
    if inst is None:
        raise not_found(f"instrument {instrument_id}")
    item = _json(inst)
    # DES reads this as a Val: value.cik and value.provider_symbols are Vals.
    # ``item`` stays for existing callers.
    value = {
        **item,
        "ticker": ok_val(inst.display_symbol, inst.source, item["retrieved_at"]),
        "cik": _cik_val(session, inst),
        "figi": unavailable_val("no OpenFIGI mapping stored yet"),
        "composite_figi": unavailable_val("no OpenFIGI mapping stored yet"),
        "security_type": ok_val(inst.kind, inst.source, item["retrieved_at"]),
        "provider_symbols": {
            "yfinance": ok_val(inst.display_symbol, inst.source, item["retrieved_at"])
        },
    }
    return {
        "status": "ok",
        "item": item,
        "value": value,
        "source": inst.source,
        "as_of": item["retrieved_at"],
        "reason": None,
    }


@router.get("/{instrument_id}/contract")
def option_contract(instrument_id: int, session: SessionDep) -> dict:
    """The stored contract for an option, in the trade form's terms. The booker
    fills its option fields from it. Not an option: unavailable."""
    inst = session.get(Instrument, instrument_id)
    if inst is None:
        raise not_found(f"instrument {instrument_id}")
    if inst.kind != "option":
        return {"status": "unavailable", "reason": "not an option"}
    c = session.get(OptionContract, instrument_id)
    if c is None:
        return {"status": "unavailable", "reason": "no contract stored for this option"}
    und = session.get(Instrument, c.underlying_instrument_id)
    return {
        "status": "ok",
        "value": {
            "underlying": und.display_symbol if und else None,
            "right": "CALL" if c.right == "C" else "PUT",
            "strike": str(c.strike),
            "expiry": c.expiry.isoformat(),
            "style": c.style,
            "multiplier": c.multiplier,
        },
    }


@router.get("/{instrument_id}/fx-pair")
def fx_pair_details(instrument_id: int, session: SessionDep) -> dict:
    """Stored FX pair (or cash currency vs USD) metadata and latest spot rate."""
    inst = session.get(Instrument, instrument_id)
    if inst is None:
        raise not_found(f"instrument {instrument_id}")
    if inst.kind == "cash":
        ccy = inst.native_currency.upper()
        if ccy == "USD":
            return {
                "status": "ok",
                "value": {
                    "base_currency": "USD",
                    "quote_currency": "USD",
                    "pair": "USD/USD",
                    "spot_rate": "1.0000",
                    "rate_date": None,
                    "source": inst.source,
                },
            }
        latest = _fx_daily_latest(session, ccy, "USD")
        return {
            "status": "ok",
            "value": {
                "base_currency": ccy,
                "quote_currency": "USD",
                "pair": f"{ccy}/USD",
                "spot_rate": str(latest[0]) if latest else None,
                "rate_date": latest[1].isoformat() if latest else None,
                "source": latest[2] if latest else inst.source,
            },
        }
    if inst.kind != "fx_pair":
        return {"status": "unavailable", "reason": "not an fx_pair"}
    pair = _fx_pair_currencies(session, inst)
    if pair is None:
        return {"status": "unavailable", "reason": "no fx_pair terms stored"}
    base, quote = pair
    latest = _fx_daily_latest(session, base, quote)
    return {
        "status": "ok",
        "value": {
            "base_currency": base,
            "quote_currency": quote,
            "pair": f"{base}/{quote}",
            "spot_rate": str(latest[0]) if latest else None,
            "rate_date": latest[1].isoformat() if latest else None,
            "source": latest[2] if latest else inst.source,
        },
    }


@router.get("/{instrument_id}/bond")
def bond_details(instrument_id: int, session: SessionDep) -> dict:
    """Stored bond terms and model valuation (D9) for TRD & DES."""
    inst = session.get(Instrument, instrument_id)
    if inst is None:
        raise not_found(f"instrument {instrument_id}")
    if inst.kind != "bond":
        return {"status": "unavailable", "reason": "not a bond"}
    bt = session.get(BondTerms, instrument_id)
    if bt is None:
        return {"status": "unavailable", "reason": "no bond terms stored"}
    valuation = _price_bond_from_curve(session, bt)
    return {
        "status": "ok",
        "value": {
            "issuer": bt.issuer,
            "coupon_rate": str(bt.coupon_rate),
            "coupon_frequency": bt.coupon_frequency,
            "day_count": bt.day_count,
            "issue_date": bt.issue_date.isoformat(),
            "maturity_date": bt.maturity_date.isoformat(),
            "face": str(bt.face),
            "currency": bt.currency,
            "callable": bt.callable,
            "credit_spread": (
                str(bt.credit_spread) if bt.credit_spread is not None else None
            ),
            "valuation": valuation,
        },
    }


@router.get("/{instrument_id}/profile", response_model=Val[dict])
def instrument_profile(instrument_id: int, session: SessionDep) -> dict:
    """Company profile for the DES page, from Yahoo (yfinance) for now.

    Each field is a Val of its own: a field Yahoo does not return is unavailable,
    never guessed. The SEC submissions source (CIK, business address) is not wired
    yet, so those stay unavailable.
    """
    from platform_data.adapters.yahoo_quote import SOURCE, lookup_profile

    inst = session.get(Instrument, instrument_id)
    if inst is None:
        raise not_found(f"instrument {instrument_id}")
    as_of = iso(dt.datetime.now(dt.UTC))
    if inst.kind == "cash":
        src = inst.source
        inst_as_of = iso(inst.retrieved_at)
        return ok_val(
            {
                "name": ok_val(inst.name, src, inst_as_of),
                "currency": ok_val(inst.native_currency, src, inst_as_of),
                "sector": ok_val("Cash & Currencies", src, inst_as_of),
                "industry": ok_val(f"{inst.native_currency} Currency", src, inst_as_of),
                "exchange": ok_val("Cash", src, inst_as_of),
                "fiscal_year_end": unavailable_val("not applicable to cash"),
                "employees": unavailable_val("not applicable to cash"),
                "description": ok_val(
                    f"Cash currency holding in {inst.native_currency}.",
                    src,
                    inst_as_of,
                ),
                "website": unavailable_val("not applicable to cash"),
            },
            src,
            inst_as_of,
        )
    if getattr(inst, "kind", None) == "bond":
        bt = session.get(BondTerms, inst.id)
        src = inst.source
        inst_as_of = iso(inst.retrieved_at)
        if bt is None:
            return ok_val(
                {
                    "name": ok_val(inst.name, src, inst_as_of),
                    "currency": ok_val(inst.native_currency, src, inst_as_of),
                    "sector": ok_val("Fixed Income", src, inst_as_of),
                    "industry": ok_val("Bond", src, inst_as_of),
                    "description": unavailable_val("no bond terms stored"),
                },
                src,
                inst_as_of,
            )
        return ok_val(
            {
                "name": ok_val(inst.name, src, inst_as_of),
                "currency": ok_val(bt.currency, src, inst_as_of),
                "sector": ok_val("Fixed Income", src, inst_as_of),
                "industry": ok_val(bt.issuer, src, inst_as_of),
                "exchange": ok_val("OTC Fixed Income", src, inst_as_of),
                "fiscal_year_end": ok_val(
                    bt.maturity_date.isoformat(), src, inst_as_of
                ),
                "employees": unavailable_val("not applicable to bonds"),
                "description": ok_val(
                    f"{bt.issuer} {bt.coupon_rate * 100:.3f}% due "
                    f"{bt.maturity_date.isoformat()} ({bt.day_count}, "
                    f"{bt.coupon_frequency}x/yr)",
                    src,
                    inst_as_of,
                ),
                "website": unavailable_val("not applicable to bonds"),
            },
            src,
            inst_as_of,
        )
    if inst.kind == "fx_pair":
        pair = _fx_pair_currencies(session, inst)
        base, quote = pair if pair else ("", "")
        src = inst.source
        inst_as_of = iso(inst.retrieved_at)
        return ok_val(
            {
                "name": ok_val(inst.name, src, inst_as_of),
                "currency": ok_val(inst.native_currency, src, inst_as_of),
                "sector": ok_val("Foreign Exchange", src, inst_as_of),
                "industry": ok_val(
                    f"Spot FX ({base}/{quote})" if base else "Spot FX",
                    src,
                    inst_as_of,
                ),
                "exchange": ok_val("OTC FX", src, inst_as_of),
                "fiscal_year_end": unavailable_val("not applicable to FX pairs"),
                "employees": unavailable_val("not applicable to FX pairs"),
                "description": ok_val(
                    f"Spot foreign exchange pair {base}/{quote} "
                    f"(1 {base} quoted in {quote})."
                    if base
                    else inst.name,
                    src,
                    inst_as_of,
                ),
                "website": unavailable_val("not applicable to FX pairs"),
                "base_currency": ok_val(base, src, inst_as_of)
                if base
                else unavailable_val("no base currency"),
                "quote_currency": ok_val(quote, src, inst_as_of)
                if quote
                else unavailable_val("no quote currency"),
            },
            src,
            inst_as_of,
        )
    raw = lookup_profile(inst.display_symbol) or {}
    fields = (
        "sector",
        "industry",
        "exchange",
        "fiscal_year_end",
        "employees",
        "description",
        "website",
    )
    value: dict[str, dict] = {
        "name": ok_val(inst.name, inst.source, iso(inst.retrieved_at)),
        "currency": ok_val(inst.native_currency, inst.source, iso(inst.retrieved_at)),
    }
    for field in fields:
        if field in raw:
            value[field] = ok_val(raw[field], SOURCE, as_of)
        else:
            value[field] = unavailable_val(f"not returned by {SOURCE}")
    if "currency" in raw:
        value["currency"] = ok_val(raw["currency"], SOURCE, as_of)
    return ok_val(value, SOURCE, as_of)


def etf_value(fund: object, source: str, as_of: str) -> dict[str, dict]:
    """DES ETF panel: each field is its own Val. Money and ratios stay strings."""

    def one(v: object, why: str) -> dict:
        return unavailable_val(why) if v is None else ok_val(str(v), source, as_of)

    miss = f"not returned by {source}"
    holdings = [
        {"symbol": s, "name": n, "weight": str(w)} for s, n, w in fund.top_holdings
    ]
    sectors = [{"sector": k, "weight": str(w)} for k, w in fund.sector_weights]
    return {
        "expense_ratio": one(fund.expense_ratio, miss),
        "aum": one(fund.aum, miss),
        "nav": one(fund.nav, miss),
        "premium_discount": one(
            fund.premium_discount, "needs both last price and NAV from " + source
        ),
        "distribution_yield": one(fund.distribution_yield, miss),
        "category": one(fund.category, miss),
        "fund_family": one(fund.fund_family, miss),
        "benchmark_index": unavailable_val(
            f"{source} has no benchmark index field; no free source wired"
        ),
        "top_holdings": ok_val(holdings, source, as_of)
        if holdings
        else unavailable_val(f"no holdings returned by {source}"),
        "sector_weights": ok_val(sectors, source, as_of)
        if sectors
        else unavailable_val(f"no sector weights returned by {source}"),
    }


@router.get("/{instrument_id}/etf", response_model=Val[dict])
def instrument_etf(instrument_id: int, session: SessionDep) -> dict:
    """ETF-specific DES metrics from Yahoo (yfinance, unofficial and delayed).

    Not an ETF: unavailable. Premium/discount is computed here in Python from the
    stored-as-returned last price and NAV; the browser only formats it. A field Yahoo
    does not return is unavailable with a reason, never estimated.
    """
    from platform_data.adapters.yahoo_quote import SOURCE, lookup_fund

    inst = session.get(Instrument, instrument_id)
    if inst is None:
        raise not_found(f"instrument {instrument_id}")
    if inst.kind != "etf":
        return unavailable_val("not an ETF")
    fund = lookup_fund(inst.display_symbol)
    if fund is None:
        return unavailable_val(f"{SOURCE} returned no fund data for this symbol")
    as_of = iso(fund.fetched_at)
    return ok_val(etf_value(fund, SOURCE, as_of), SOURCE, as_of)


@router.get("/{instrument_id}/locations", response_model=Val[dict])
def instrument_locations(instrument_id: int, session: SessionDep) -> dict:
    """Company locations come from the GIS service (#355). Until it is
    configured the answer is unavailable."""
    if session.get(Instrument, instrument_id) is None:
        raise not_found(f"instrument {instrument_id}")
    return unavailable_val("GIS unavailable: locations source not configured (#355)")


@router.post("", status_code=201)
def create_instrument(body: InstrumentIn, session: SessionDep) -> dict:
    fx_currencies: tuple[str, str] | None = None
    if body.kind == "fx_pair":
        if body.base_currency and body.quote_currency:
            b, q = body.base_currency.upper(), body.quote_currency.upper()
            if b == q:
                raise HTTPException(
                    422,
                    {
                        "code": "bad_fx_pair",
                        "detail": "base_currency and quote_currency must differ",
                    },
                )
            fx_currencies = (b, q)
        else:
            fx_currencies = _parse_fx_pair(body.display_symbol)
            if fx_currencies is None:
                raise HTTPException(
                    422,
                    {
                        "code": "bad_fx_pair",
                        "detail": "fx_pair requires base_currency and quote_currency",
                    },
                )
    if body.kind == "bond" and body.bond_terms is not None:
        bt_in = body.bond_terms
        if bt_in.maturity_date <= bt_in.issue_date:
            raise HTTPException(
                422,
                {
                    "code": "bad_bond_terms",
                    "detail": "maturity_date must be after issue_date",
                },
            )
        if bt_in.day_count not in DAY_COUNTS:
            raise HTTPException(
                422,
                {
                    "code": "bad_bond_terms",
                    "detail": f"day_count must be one of {DAY_COUNTS}",
                },
            )
    inst = Instrument(
        kind=body.kind,
        display_symbol=body.display_symbol,
        name=body.name,
        native_currency=body.native_currency.upper(),
        exchange_id=body.exchange_id,
        source=body.source,
    )
    session.add(inst)
    try:
        session.flush()
        if fx_currencies is not None:
            session.add(
                FxPair(
                    instrument_id=inst.id,
                    base_currency=fx_currencies[0],
                    quote_currency=fx_currencies[1],
                    source=body.source,
                )
            )
        if body.kind == "bond" and body.bond_terms is not None:
            bt_in = body.bond_terms
            session.add(
                BondTerms(
                    instrument_id=inst.id,
                    issuer=bt_in.issuer,
                    coupon_rate=bt_in.coupon_rate,
                    coupon_frequency=bt_in.coupon_frequency,
                    day_count=bt_in.day_count,
                    issue_date=bt_in.issue_date,
                    maturity_date=bt_in.maturity_date,
                    face=bt_in.face,
                    currency=bt_in.currency.upper(),
                    callable=bt_in.callable,
                    credit_spread=bt_in.credit_spread,
                    source=body.source,
                )
            )
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(
            409, {"code": "constraint", "detail": str(exc.orig)[:300]}
        ) from exc
    session.refresh(inst)
    return {"status": "ok", "item": _json(inst)}


_PRICE_RANGE_DAYS = {"1M": 31, "3M": 92, "6M": 183, "1Y": 366, "5Y": 1827, "Max": None}


@router.get("/{instrument_id}/prices")
def instrument_prices(
    instrument_id: int,
    session: SessionDep,
    range: str = Query("1Y", pattern="^(1M|3M|6M|1Y|5Y|Max)$"),  # noqa: A002
    max_points: int = Query(5000, ge=1, le=10000),
) -> dict:
    """Stored daily closes for the GP page: Val of {bars, source, adjusted, as_of}.

    Bars are [date, open, high, low, close, volume] as strings. Nothing is filled in:
    no stored rows means unavailable.
    """
    inst = session.get(Instrument, instrument_id)
    if inst is None:
        raise not_found(f"instrument {instrument_id}")
    # Load this company's prices now if a search just created it (no background job).
    loaded = ondemand.ensure("prices", instrument_id)
    stmt = select(PriceDaily).where(PriceDaily.instrument_id == instrument_id)
    days = _PRICE_RANGE_DAYS[range]
    if days is not None:
        since = dt.datetime.now(dt.UTC).date() - dt.timedelta(days=days)
        stmt = stmt.where(PriceDaily.trade_date >= since)
    rows = session.scalars(
        stmt.order_by(PriceDaily.trade_date.desc()).limit(max_points)
    ).all()
    if not rows and (
        inst.kind == "fx_pair"
        or (inst.kind == "cash" and inst.native_currency.upper() != "USD")
    ):
        pair = (
            _fx_pair_currencies(session, inst)
            if inst.kind == "fx_pair"
            else (inst.native_currency.upper(), "USD")
        )
        if pair is not None:
            base, quote = pair
            fx_stmt = select(FxDaily).where(
                FxDaily.base == base, FxDaily.quote == quote
            )
            inv_stmt = select(FxDaily).where(
                FxDaily.base == quote, FxDaily.quote == base
            )
            if days is not None:
                since = dt.datetime.now(dt.UTC).date() - dt.timedelta(days=days)
                fx_stmt = fx_stmt.where(FxDaily.rate_date >= since)
                inv_stmt = inv_stmt.where(FxDaily.rate_date >= since)
            fx_rows = session.scalars(
                fx_stmt.order_by(FxDaily.rate_date.desc()).limit(max_points)
            ).all()
            invert = False
            if not fx_rows:
                fx_rows = session.scalars(
                    inv_stmt.order_by(FxDaily.rate_date.desc()).limit(max_points)
                ).all()
                invert = True
            if fx_rows:
                fx_rows.reverse()
                bars = [
                    [
                        r.rate_date.isoformat(),
                        None,
                        None,
                        None,
                        str(Decimal(1) / r.rate if invert else r.rate),
                        None,
                    ]
                    for r in fx_rows
                ]
                return ok_val(
                    {
                        "bars": bars,
                        "source": fx_rows[-1].source,
                        "adjusted": False,
                        "as_of": iso(fx_rows[-1].retrieved_at),
                    },
                    fx_rows[-1].source,
                    iso(fx_rows[-1].retrieved_at),
                )
    if not rows:
        return unavailable_val(
            loaded.reason or f"no daily prices stored for {inst.display_symbol}"
        )
    rows.reverse()

    def text(v):  # noqa: ANN001
        # A value the source did not supply is null, never an empty string.
        return None if v is None else str(v)

    bars = [
        [
            r.trade_date.isoformat(),
            text(r.open),
            text(r.high),
            text(r.low),
            text(r.close),
            text(r.volume),
        ]
        for r in rows
    ]
    source = rows[-1].source
    as_of = iso(rows[-1].retrieved_at)
    value = {"bars": bars, "source": source, "adjusted": False, "as_of": as_of}
    return ok_val(value, source, as_of)
