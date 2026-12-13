"""Instrument reference routes (#112).

Each stored instrument keeps the ``source`` that supplied it. A POST must name
one. Nothing is guessed: unknown fields stay null.
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.cik import SEC_SOURCE, resolve_cik, stored_cik
from app.api.db.models_market import PriceDaily, QuoteSnapshot
from app.api.db.models_ref import Exchange, Instrument, OptionContract
from app.api.deps import SessionDep, iso, money, not_found
from app.api.val import Val, ok_val, unavailable_val
from app.worker import ondemand

router = APIRouter(prefix="/api/instruments", tags=["instruments"])


class InstrumentIn(BaseModel):
    kind: Literal["equity", "etf", "option", "bond", "fx_pair", "cash"]
    display_symbol: str = Field(min_length=1)
    name: str = Field(min_length=1)
    native_currency: str = Field(default="USD", min_length=3, max_length=3)
    exchange_id: int | None = None
    source: str = Field(min_length=1, description="where this record came from")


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
) -> dict:
    """Browse or search securities. ``q`` matches the ticker or the name (the picker
    on the trade form), and ``kind`` keeps one asset class."""
    stmt = select(Instrument)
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
        added = _add_from_yahoo(session, q)
        if added is not None:
            matches = [added]
    return ResolveResponse(matches=matches)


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
    return stored or inst.display_symbol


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
