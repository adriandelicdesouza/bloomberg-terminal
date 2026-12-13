"""Job: warm the HEAT market cache (S&P 500 list and quote market caps) into Postgres.

Runs in the worker, so the API never waits on upstream calls after a restart: it reads
``market.index_constituent`` and ``market.quote_snapshot`` at start. Quotes are fetched
one symbol at a time with ``qs.DELAY_S`` between calls. A failed constituent fetch falls
back to the stored list; a failed quote keeps the stored value. Every stored value keeps
its source and fetch time.
"""

from __future__ import annotations

import datetime as dt
import logging
import time
from collections.abc import Callable, Mapping
from typing import Any

from platform_data.adapters import index_constituents as ic
from platform_data.adapters import price_history as ph
from platform_data.adapters import quote_snapshot as qs

from app.market_store import INDEX_SP500, PgMarketStore
from app.worker.config import conninfo
from app.worker.jobs import Job, TransientError, register, slot_key

NAME = "market_snapshot_warm"
log = logging.getLogger(__name__)


HISTORY_BATCH = 100


def warm(
    store,
    fetch_constituents: Callable[[], list[ic.Constituent]] = ic.fetch_constituents,
    fetch_fast_info: Callable[[str], dict | None] = qs.fetch_fast_info,
    sleep: Callable[[float], None] = time.sleep,
    now: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC),
    fetch_history: Callable[[list[str]], dict] = ph.fetch_closes_batch,
) -> dict[str, int]:
    counts = {
        "constituents": 0,
        "history_saved": 0,
        "quotes_saved": 0,
        "quotes_unavailable": 0,
    }
    try:
        rows = fetch_constituents()
    except ic.ConstituentsError as exc:
        log.warning(
            "market_snapshot_warm: constituents fetch failed, using stored list"
        )
        rows = []
        stored = store.load_constituents(INDEX_SP500)
        if stored is None:
            raise TransientError(str(exc)) from exc
        symbols = [c.yahoo_symbol for c in stored[0]]
    else:
        store.save_constituents(
            INDEX_SP500, rows, rows[0].fetched_at if rows else now()
        )
        counts["constituents"] = len(rows)
        symbols = [c.yahoo_symbol for c in rows]
    for i in range(0, len(symbols), HISTORY_BATCH):
        chunk = symbols[i : i + HISTORY_BATCH]
        try:
            got = fetch_history(chunk)
        except Exception:  # noqa: BLE001 - a failed batch keeps the stored closes
            log.warning("market_snapshot_warm: history batch failed", exc_info=True)
            continue
        fetched_at = now()
        for sym, closes in got.items():
            if closes:
                store.save_history(sym, closes, fetched_at)
                counts["history_saved"] += 1
    for sym in symbols:
        snap = qs.snapshot(sym, fetch_fast_info(sym), now())
        if snap.last is None:
            counts["quotes_unavailable"] += 1
        else:
            store.save_quotes([snap])
            counts["quotes_saved"] += 1
        sleep(qs.DELAY_S)
    return counts


def make_job(
    store_factory: Callable[[], Any] | None = None,
) -> Callable[[Mapping[str, Any]], dict[str, int]]:
    def _job(params: Mapping[str, Any]) -> dict[str, int]:
        store = store_factory() if store_factory else PgMarketStore(conninfo)
        return warm(store)

    return _job


register(Job(NAME, make_job(), slot_key(NAME, "minute")))
