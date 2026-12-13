"""Job: nightly revalue (#140, spec 05 ``revalue_rescore``, D20), NAV part.

For each account (or ``account`` id in params): build the ledger from ``pf`` events,
value open positions at the latest stored close on or before the date, translate with
the latest stored ``<ccy>/USD`` rate on or before the date, and run the portfolio P&L
identity (``portfolio.nav.reconcile``). The NAV row goes to ``pf.nav_daily``:
``nav_usd``, ``cash_by_currency``, ``total_pnl_usd`` (realized + unrealized + income,
since inception) and ``day_pnl_usd`` (change from the previous stored NAV date).

Unavailable, never guessed: if a position has no stored close, a currency has no rate,
or the ledger cannot be loaded, no NAV row is written for that date and a ``missing``
flag is recorded for the run. A mark or rate dated before the valuation date is used and
flagged ``stale`` (more than 4 days old) or ``fx_missing`` (not on the date).

Dates: the slot's Toronto date, or a ``from``..``to`` range for a backfill, processed in
ascending order so each day's P&L change sees the previous day. ``pf.nav_daily`` has one
row per (account, date); an existing row is kept (``ON CONFLICT DO NOTHING``), so a
rerun never replaces a stored NAV.

After the NAV rows, each held or watched equity gets an engine run and belief run
(``val.runs``, ``val.belief_runs``, only when the input hash is new), an audit
(``val.audit``) and a signal score (``sig.scores``); see ``app/worker/rescore.py``.
Valuation uses the latest stored inputs, so a backfill runs it once, for the range's
last date. A name that cannot be valued gets a ``missing`` flag with the reason.
Params: ``instrument`` (symbol) limits the valuation step, ``nav_only`` skips it.

Idempotency key ``revalue_rescore:YYYY-MM-DD`` (slot date).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import psycopg
from portfolio.cash import CashEntry
from portfolio.ledger import build_ledger
from portfolio.nav import Marks, ReconciliationError, reconcile
from sqlalchemy import create_engine, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.api.db.models_pf import Account, NavDaily
from app.api.db.models_ref import Instrument
from app.api.db.pf_loader import LoaderError, instrument_terms, load_events
from app.worker.config import conninfo
from app.worker.jobs import Job, register, slot_key, slot_trading_date

NAME = "revalue_rescore"
TZ = ZoneInfo("America/Toronto")
USD = "USD"
STALE_DAYS = 4
ZERO = Decimal(0)
# Lazy-imported in _rescore_universe to avoid a circular import; tests may monkeypatch.
get_bundle = None


def _session_factory() -> Session:
    engine = create_engine(
        "postgresql+psycopg://", creator=lambda: psycopg.connect(conninfo())
    )
    return Session(engine)


def dates(params: Mapping[str, Any]) -> list[dt.date]:
    slot_date = slot_trading_date(params["slot"])
    start = dt.date.fromisoformat(params["from"]) if params.get("from") else slot_date
    end = dt.date.fromisoformat(params["to"]) if params.get("to") else slot_date
    if start > end:
        raise ValueError(f"from {start} is after to {end}")
    return [start + dt.timedelta(days=i) for i in range((end - start).days + 1)]


def _flag(
    session: Session, run_id: int | None, iid: int | None, flag: str, detail: str
) -> None:
    if run_id is None:
        return
    session.execute(
        text(
            "INSERT INTO jobs.data_quality (run_id, instrument_id, flag, detail) "
            "VALUES (:run, :iid, :flag, :detail)"
        ),
        {"run": run_id, "iid": iid, "flag": flag, "detail": detail},
    )


def _marks(
    session: Session, ids: list[int], end: dt.date, run_id: int | None
) -> dict[str, Decimal]:
    if not ids:
        return {}
    rows = session.execute(
        text(
            """
            SELECT DISTINCT ON (instrument_id) instrument_id, trade_date, close
            FROM market.prices_daily
            WHERE instrument_id = ANY(:ids) AND trade_date <= :end
            ORDER BY instrument_id, trade_date DESC
            """
        ),
        {"ids": ids, "end": end},
    ).all()
    out: dict[str, Decimal] = {}
    for iid, as_of, close in rows:
        out[str(iid)] = Decimal(close)
        if (end - as_of).days > STALE_DAYS:
            _flag(session, run_id, iid, "stale", f"close from {as_of} used for {end}")
    missing = [i for i in ids if str(i) not in out]
    if missing:
        mark_rows = session.execute(
            text(
                """
                SELECT DISTINCT ON (instrument_id) instrument_id, mark_date, value
                FROM market.marks
                WHERE instrument_id = ANY(:ids) AND mark_date <= :end
                ORDER BY instrument_id, mark_date DESC, id DESC
                """
            ),
            {"ids": missing, "end": end},
        ).all()
        for iid, as_of, val in mark_rows:
            out[str(iid)] = Decimal(val)
            if (end - as_of).days > STALE_DAYS:
                _flag(
                    session, run_id, iid, "stale", f"mark from {as_of} used for {end}"
                )
    return out


def _fx(
    session: Session, ccys: set[str], end: dt.date, run_id: int | None
) -> dict[str, Decimal]:
    out: dict[str, Decimal] = {USD: Decimal(1)}
    others = sorted(c for c in ccys if c != USD)
    if not others:
        return out
    rows = session.execute(
        text(
            """
            SELECT DISTINCT ON (base) base, rate_date, rate
            FROM market.fx_daily
            WHERE quote = :usd AND base = ANY(:bases) AND rate_date <= :end
            ORDER BY base, rate_date DESC
            """
        ),
        {"usd": USD, "bases": others, "end": end},
    ).all()
    for base, rate_date, rate in rows:
        out[base] = Decimal(rate)
        if rate_date != end:
            _flag(
                session,
                run_id,
                None,
                "fx_missing",
                f"{base}/USD from {rate_date} used for {end}",
            )
    return out


# Manual cash rows keep ids clear of trade and corporate action ids (portfolio.cash).
MANUAL_ID_BASE = 1_000_000_000


def _manual_cash(
    session: Session, account_id: int, name: str, end: dt.date
) -> list[CashEntry]:
    """Manual cash rows (deposits, withdrawals, fees) up to ``end``.

    Trade and dividend cash come from the events, so rows tied to a trade or a
    corporate action are left out."""
    rows = session.execute(
        text(
            """
            SELECT id, currency, amount, kind, entry_date, corrects_id
            FROM pf.cash_ledger
            WHERE account_id = :a AND entry_date <= :end
              AND trade_id IS NULL AND corporate_action_id IS NULL
            ORDER BY entry_date, id
            """
        ),
        {"a": account_id, "end": end},
    ).all()
    return [
        CashEntry(
            id=MANUAL_ID_BASE + int(r.id),
            account=name,
            currency=str(r.currency).strip(),
            amount=Decimal(r.amount),
            kind=r.kind,
            entry_date=r.entry_date,
            corrects_id=(
                MANUAL_ID_BASE + int(r.corrects_id)
                if r.corrects_id is not None
                else None
            ),
        )
        for r in rows
    ]


def convert_marks(
    prices: dict[str, Decimal],
    listing: Mapping[str, str],
    position_ccy: Mapping[str, str],
    fx: Mapping[str, Decimal],
    end: dt.date,
) -> dict[str, Decimal]:
    """Express each mark in its position currency. fx is USD per unit of each currency.

    A mark whose listing currency matches the position is returned unchanged. A
    mismatch without an FX rate is refused, never left unconverted.
    """
    out: dict[str, Decimal] = {}
    for inst, price in prices.items():
        native, pos = listing.get(inst), position_ccy.get(inst)
        if native and pos and native != pos:
            if native not in fx or pos not in fx:
                raise ReconciliationError(f"no FX for {native}/{pos} on {end}")
            out[inst] = price * fx[native] / fx[pos]
        else:
            out[inst] = price
    return out


def _listing_currencies(session: Session, ids: list[int]) -> dict[str, str]:
    """Native (listing) currency per instrument id, as a string key."""
    if not ids:
        return {}
    rows = session.execute(
        text("SELECT id, native_currency FROM ref.instruments WHERE id = ANY(:ids)"),
        {"ids": ids},
    ).all()
    return {str(i): str(c).strip() for i, c in rows}


def _value_account(
    session: Session, account_id: int, name: str, end: dt.date, run_id: int | None
) -> int:
    """Write one account's NAV row for ``end``. Returns 1 when a row was written."""
    prev = session.execute(
        text(
            "SELECT total_pnl_usd FROM pf.nav_daily "
            "WHERE account_id = :a AND as_of_date < :end "
            "ORDER BY as_of_date DESC LIMIT 1"
        ),
        {"a": account_id, "end": end},
    ).scalar()
    try:
        # Positions on `end`, not today: a position sold later needs its mark that day.
        events = [e for e in load_events(session, account_id) if e.trade_date <= end]
        ledger = build_ledger(events)
        ids = sorted({int(p.instrument) for p in ledger.positions})
        terms = instrument_terms(session, {int(i) for i in ids})
        prices = _marks(session, ids, end, run_id)
        # A mark is in the listing's currency. The position is in its trade currency, so
        # convert the mark on the same day (BBD.B: CAD listing, USD trades).
        listing = _listing_currencies(session, ids)
        position_ccy = {str(p.instrument): p.currency for p in ledger.positions}
        ccys = {p.currency for p in ledger.positions}
        ccys |= {e.currency for e in events if getattr(e, "currency", None)}
        ccys |= {listing[i] for i in prices if i in listing}
        fx = _fx(session, ccys | {USD}, end, run_id)
        prices = convert_marks(prices, listing, position_ccy, fx, end)
        marks = Marks(
            prices=prices,
            multipliers={str(i): mult for i, (_, mult) in terms.items()},
        )
        manual = _manual_cash(session, account_id, name, end)
        rec = reconcile(events, manual, marks, fx, end)
        rec.assert_holds()
    except (LoaderError, ReconciliationError) as exc:
        _flag(session, run_id, None, "missing", f"account {name} on {end}: {exc}")
        return 0
    total = rec.usd.pnl
    day = total - prev if prev is not None else total
    cash = {k: str(v) for k, v in rec.nav.cash.items()}
    stmt = insert(NavDaily).values(
        account_id=account_id,
        as_of_date=end,
        nav_usd=rec.nav.usd,
        cash_by_currency=cash,
        day_pnl_usd=day,
        total_pnl_usd=total,
    )
    # A rerun refreshes the day. The value is derived from stored inputs and can
    # change when a price or a cash entry is added later.
    stmt = stmt.on_conflict_do_update(
        index_elements=["account_id", "as_of_date"],
        set_={
            "nav_usd": stmt.excluded.nav_usd,
            "cash_by_currency": stmt.excluded.cash_by_currency,
            "day_pnl_usd": stmt.excluded.day_pnl_usd,
            "total_pnl_usd": stmt.excluded.total_pnl_usd,
            "written_at": text("now()"),
        },
    )
    session.execute(stmt)
    return 1


def _equities(session: Session, only: str | None) -> list[Instrument]:
    """Active equities held, on the watchlist, or named by ``instrument`` (symbol)."""
    q = select(Instrument).where(Instrument.is_active, Instrument.kind == "equity")
    if only:
        return list(session.scalars(q.where(Instrument.display_symbol == only)))
    held = text(
        "SELECT instrument_id FROM pf.trades UNION "
        "SELECT instrument_id FROM pf.watchlist"
    )
    return list(
        session.scalars(q.where(Instrument.id.in_(held)).order_by(Instrument.id))
    )


def _rescore_universe(
    session: Session, params: Mapping[str, Any], day: dt.date, run_id: int | None
) -> dict[str, int]:
    """Engine run, belief run, audit and signal rescore for each equity, as of ``day``.

    Valuation reads the latest stored inputs, so it cannot be rebuilt for a past date.
    A backfill therefore runs it once, for the last date of the range. An instrument
    that cannot be valued is flagged ``missing`` with the reason and skipped."""
    out = {"valued": 0, "audits": 0, "scores": 0, "unavailable": 0}
    from app.api.valuation.assumptions import Unavailable
    from app.api.valuation.service import get_bundle as _default_get_bundle
    from app.worker import rescore

    bundle_fn = get_bundle or _default_get_bundle
    now = params.get("now") or dt.datetime.now(dt.UTC)
    for inst in _equities(session, params.get("instrument")):
        try:
            trigger = rescore.trigger_for(session, inst.id, day)
            bundle = bundle_fn(session, inst, now, trigger=trigger)
            added = rescore.rescore(session, bundle)
            session.commit()
        except Exception as exc:  # one name must not stop the rest
            session.rollback()
            why = "valuation unavailable" if isinstance(exc, Unavailable) else "failed"
            _flag(session, run_id, inst.id, "missing", f"rescore {why}: {exc}")
            session.commit()
            out["unavailable"] += 1
            continue
        out["valued"] += 1
        out["audits"] += added["audits"]
        out["scores"] += added["scores"]
    return out


def run_revalue(session: Session, params: Mapping[str, Any]) -> dict[str, int]:
    run_id = params.get("run_id")
    accounts = session.query(Account).all()
    if params.get("account"):
        accounts = [a for a in accounts if a.name == params["account"]]
    counts = {"days": 0, "accounts": len(accounts), "nav_rows": 0}
    days = dates(params)
    for day in days:
        counts["days"] += 1
        for acct in accounts:
            counts["nav_rows"] += _value_account(
                session, acct.id, acct.name, day, run_id
            )
    session.commit()  # keep the NAV rows if a valuation step fails
    if not params.get("nav_only"):
        counts.update(_rescore_universe(session, params, days[-1], run_id))
    return counts


def make_job(
    session_factory: Callable[[], Session] = _session_factory,
) -> Callable[[Mapping[str, Any]], dict[str, int]]:
    def fn(params: Mapping[str, Any]) -> dict[str, int]:
        with session_factory() as session:
            counts = run_revalue(session, params)
            session.commit()
        return counts

    return fn


JOB = register(Job(NAME, make_job(), slot_key(NAME, "day")))
