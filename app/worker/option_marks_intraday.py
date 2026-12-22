"""Job: intraday refresh of held option marks (#674, ``option_marks_intraday``).

Every 15 minutes on US trading days, 09:00-16:00 America/Toronto (Toronto and New York
share a clock), and only inside regular hours (09:30-16:00 ET, the close inclusive):

1. Universe: every option contract in PORT (``pf.trades``) that has not expired, grouped
   by underlying and expiry.
2. Underlying spot: one delayed Yahoo quote per underlying, stored in
   ``market.quote_history`` so the live mark uses it (the daily close is yesterday's).
3. Chain: the listed chain for each (underlying, expiry) from the yfinance adapter. The
   held contracts' quotes are stored as ``market.option_chain_snapshots`` rows at this
   slot's minute, ``ON CONFLICT DO NOTHING``, so a rerun does not duplicate rows.
4. Marks: each held contract that got a fresh snapshot is re-marked for today with
   ``mark_and_store_option`` (live spot), which upserts ``market.marks``. A contract
   with no fresh quote keeps its last mark and is counted as unavailable.

Failed fetches store nothing. The adapters give a fetch time but no quote time, so the
source and retrieval time on every row show when it was fetched. The nightly
``chain_snapshot`` job still builds the surface and the daily vol metrics.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from zoneinfo import ZoneInfo

from platform_data.result import Err
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.api.db.models_market import OptionChainSnapshot
from app.api.db.models_ref import Instrument
from app.api.market_hours import is_us_market_open
from app.api.option_marks import mark_and_store_option
from app.worker.jobs import Job, register, slot_key

NAME = "option_marks_intraday"
TZ_NAME = "America/Toronto"


@dataclass(frozen=True)
class HeldContract:
    contract_id: int
    underlying_id: int
    underlying_symbol: str
    occ_symbol: str
    expiry: dt.date


def held_contracts(session: Session, today: dt.date) -> list[HeldContract]:
    """Unexpired option contracts that appear in PORT trades."""
    rows = session.execute(
        text(
            """
            SELECT oc.instrument_id, oc.underlying_instrument_id,
                   COALESCE(y.value, ui.display_symbol), oi.display_symbol, oc.expiry
            FROM pf.trades t
            JOIN ref.option_contracts oc ON oc.instrument_id = t.instrument_id
            JOIN ref.instruments oi ON oi.id = oc.instrument_id
            JOIN ref.instruments ui ON ui.id = oc.underlying_instrument_id
            LEFT JOIN ref.instrument_identifiers y
              ON y.instrument_id = ui.id AND y.scheme = 'yahoo' AND y.valid_to IS NULL
            WHERE oc.expiry >= :today
            GROUP BY oc.instrument_id, oc.underlying_instrument_id,
                     COALESCE(y.value, ui.display_symbol), oi.display_symbol, oc.expiry
            ORDER BY COALESCE(y.value, ui.display_symbol), oc.expiry, oi.display_symbol
            """
        ),
        {"today": today},
    ).all()
    return [
        HeldContract(int(r[0]), int(r[1]), str(r[2]), str(r[3]), r[4]) for r in rows
    ]


def _store_underlying_quote(session: Session, instrument_id: int, quote: Any) -> bool:
    if quote is None or quote.last is None or quote.last <= 0:
        return False
    session.execute(
        text(
            "INSERT INTO market.quote_history "
            "(instrument_id, quoted_at, last, bid, ask, source, retrieved_at) "
            "VALUES (:i, :qt, :l, NULL, NULL, :s, :r) "
            "ON CONFLICT (instrument_id, quoted_at, source) DO NOTHING"
        ),
        {
            "i": instrument_id,
            "qt": quote.fetched_at,
            "l": quote.last,
            "s": "yahoo:yfinance",
            "r": dt.datetime.now(dt.UTC),
        },
    )
    return True


def refresh(
    session: Session,
    *,
    chains: Any,
    quote_fetch: Callable[[str], Any],
    slot: dt.datetime,
    today: dt.date,
) -> dict[str, int]:
    counts = {"contracts": 0, "snapshots": 0, "marked": 0, "unavailable": 0}
    contracts = held_contracts(session, today)
    counts["contracts"] = len(contracts)
    if not contracts:
        return counts
    snap_ts = slot.astimezone(dt.UTC).replace(second=0, microsecond=0)

    groups: dict[tuple[int, str], list[HeldContract]] = {}
    for c in contracts:
        groups.setdefault((c.underlying_id, c.underlying_symbol), []).append(c)

    for (underlying_id, symbol), held in groups.items():
        if _store_underlying_quote(session, underlying_id, quote_fetch(symbol)):
            session.flush()

        by_expiry: dict[dt.date, list[HeldContract]] = {}
        for c in held:
            by_expiry.setdefault(c.expiry, []).append(c)

        for expiry, group in by_expiry.items():
            result = chains.chain(symbol, expiry)
            if isinstance(result, Err):
                counts["unavailable"] += len(group)
                continue
            wanted = {c.occ_symbol: c for c in group}
            quotes = {q.occ_symbol: q for q in result.value if q.occ_symbol in wanted}
            missing = [c for c in group if c.occ_symbol not in quotes]
            counts["unavailable"] += len(missing)
            if not quotes:
                continue

            ids = dict(
                session.execute(
                    text(
                        "SELECT display_symbol, id FROM ref.instruments "
                        "WHERE kind = 'option' AND display_symbol = ANY(:s)"
                    ),
                    {"s": list(quotes)},
                ).all()
            )
            rows = [
                {
                    "underlying_id": underlying_id,
                    "snapshot_ts": snap_ts,
                    "contract_id": wanted[occ].contract_id,
                    "bid": q.bid,
                    "ask": q.ask,
                    "last": q.last,
                    "volume": q.volume,
                    "open_interest": q.open_interest,
                    "iv_vendor": q.implied_vol,
                    "last_trade_time": q.last_trade_time,
                    "currency": session.get(Instrument, underlying_id).native_currency,
                    "source": q.source,
                    "retrieved_at": q.retrieved_at,
                }
                for occ, q in quotes.items()
                if occ in ids and ids[occ] == wanted[occ].contract_id
            ]
            if not rows:
                counts["unavailable"] += len(quotes)
                continue
            session.execute(
                insert(OptionChainSnapshot)
                .values(rows)
                .on_conflict_do_nothing(constraint="uq_option_chain_key")
            )
            session.flush()
            counts["snapshots"] += len(rows)

            for row in rows:
                if mark_and_store_option(session, row["contract_id"]) is not None:
                    counts["marked"] += 1
                else:
                    counts["unavailable"] += 1
    session.commit()
    return counts


def make_job(
    chains: Any | None = None,
    quote_fetch: Callable[[str], Any] | None = None,
) -> Callable[[Mapping[str, Any]], dict[str, int]]:
    def _job(params: Mapping[str, Any]) -> dict[str, int]:
        slot = params.get("slot")
        now = slot if isinstance(slot, dt.datetime) else dt.datetime.now(dt.UTC)
        if params.get("if_open", True) and not is_us_market_open(
            now, inclusive_close=True
        ):
            return {"market_closed": 1}

        src = chains
        fetch = quote_fetch
        if src is None:
            from platform_data.adapters.yf import YFinanceSource

            src = YFinanceSource()
        if fetch is None:
            from platform_data.adapters.yahoo_quote import fetch_quote

            fetch = fetch_quote

        from app.worker.chains import _session

        session = _session()
        try:
            today = now.astimezone(ZoneInfo(TZ_NAME)).date()
            return refresh(
                session, chains=src, quote_fetch=fetch, slot=now, today=today
            )
        finally:
            session.close()

    return _job


register(Job(NAME, make_job(), slot_key(NAME, "minute")))
