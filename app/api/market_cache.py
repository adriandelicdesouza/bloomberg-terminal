"""In-process cache for index constituents and quote snapshots (general market-data
layer).

* Constituents: fetched on first request and refreshed after ``CONSTITUENT_TTL``.
* Quotes: a symbol is queued on first request. One worker thread fetches queued symbols
one at
  a time, pausing ``DELAY_S`` between calls, and keeps each snapshot for ``QUOTE_TTL``.

Nothing is persisted: a restart empties the cache and the first request warms it again.
Every
value keeps its source and fetch time. Failed fetches leave the last good value in
place.
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from decimal import Decimal

from platform_data.adapters import index_constituents as ic
from platform_data.adapters import price_history as ph
from platform_data.adapters import quote_snapshot as qs

from app.market_store import INDEX_SP500

log = logging.getLogger(__name__)

CONSTITUENT_TTL = dt.timedelta(hours=24)
QUOTE_TTL = dt.timedelta(minutes=30)
HISTORY_TTL = dt.timedelta(minutes=30)
HISTORY_BATCH = 100


@dataclass
class _Constituents:
    rows: list[ic.Constituent]
    fetched_at: dt.datetime


@dataclass
class CacheState:
    """What a caller needs to build a response."""

    constituents: list[ic.Constituent] | None
    constituents_error: str | None
    quotes: dict[str, qs.QuoteSnapshot] = field(default_factory=dict)
    pending: list[str] = field(default_factory=list)
    history: dict[str, list[tuple[dt.date, Decimal]]] = field(default_factory=dict)
    history_pending: list[str] = field(default_factory=list)


class MarketCache:
    def __init__(
        self,
        fetch_constituents=ic.fetch_constituents,
        fetch_fast_info=qs.fetch_fast_info,
        fetch_history=ph.fetch_closes_batch,
        sleep=time.sleep,
        now=lambda: dt.datetime.now(dt.UTC),
        store=None,
    ) -> None:
        self._store = store
        self._hydrated = store is None
        self._fetch_constituents = fetch_constituents
        self._fetch_fast_info = fetch_fast_info
        self._fetch_history = fetch_history
        self._history: dict[str, tuple[dt.datetime, list]] = {}
        self._history_queued: set[str] = set()
        self._history_busy = False
        self._sleep = sleep
        self._now = now
        self._lock = threading.Lock()
        self._constituents: _Constituents | None = None
        self._constituents_error: str | None = None
        self._constituents_busy = False
        self._quotes: dict[str, qs.QuoteSnapshot] = {}
        self._queue: deque[str] = deque()
        self._queued: set[str] = set()
        self._worker: threading.Thread | None = None

    # ----- index constituents
    def _hydrate(self) -> None:
        """Load the last stored constituents and quotes once, so a restart serves them
        at once. A store error leaves the cache empty and retries on the next call."""
        if self._hydrated:
            return
        try:
            loaded = self._store.load_constituents(INDEX_SP500)
            quotes = self._store.load_quotes()
            history = self._store.load_history()
        except Exception:  # noqa: BLE001 - the store is optional; the fetch path still works
            log.warning("market cache: could not load stored snapshots", exc_info=True)
            return
        with self._lock:
            if loaded is not None and self._constituents is None:
                rows, fetched_at = loaded
                self._constituents = _Constituents(rows, fetched_at)
            for sym, snap in quotes.items():
                self._quotes.setdefault(sym, snap)
            for sym, entry in history.items():
                self._history.setdefault(sym, entry)
            self._hydrated = True

    def _persist_history(self, sym: str, closes: list, fetched_at) -> None:
        if self._store is None:
            return
        try:
            self._store.save_history(sym, closes, fetched_at)
        except Exception:  # noqa: BLE001
            log.warning("market cache: could not save history %s", sym, exc_info=True)

    def _persist_constituents(self, rows: list[ic.Constituent], fetched_at) -> None:
        if self._store is None:
            return
        try:
            self._store.save_constituents(INDEX_SP500, rows, fetched_at)
        except Exception:  # noqa: BLE001 - a failed save must not fail the fetch
            log.warning("market cache: could not save constituents", exc_info=True)

    def _persist_quote(self, snap: qs.QuoteSnapshot) -> None:
        if self._store is None:
            return
        try:
            self._store.save_quotes([snap])
        except Exception:  # noqa: BLE001
            log.warning(
                "market cache: could not save quote %s", snap.symbol, exc_info=True
            )

    def constituents(self) -> CacheState:
        self._hydrate()
        with self._lock:
            stale = (
                self._constituents is None
                or self._now() - self._constituents.fetched_at > CONSTITUENT_TTL
            )
            if stale and not self._constituents_busy:
                self._constituents_busy = True
                threading.Thread(target=self._load_constituents, daemon=True).start()
            rows = self._constituents.rows if self._constituents else None
            return CacheState(
                constituents=rows, constituents_error=self._constituents_error
            )

    def _load_constituents(self) -> None:
        try:
            rows = self._fetch_constituents()
            fetched_at = self._now()
            with self._lock:
                self._constituents = _Constituents(rows, fetched_at)
                self._constituents_error = None
            self._persist_constituents(rows, fetched_at)
        except ic.ConstituentsError as exc:
            with self._lock:
                self._constituents_error = str(exc)
        finally:
            with self._lock:
                self._constituents_busy = False

    # ----- quotes
    def quotes(self, symbols: list[str]) -> CacheState:
        """Snapshots for ``symbols`` that are fresh; stale or missing ones are
        queued."""
        self._hydrate()
        now = self._now()
        with self._lock:
            found: dict[str, qs.QuoteSnapshot] = {}
            pending: list[str] = []
            for sym in symbols:
                snap = self._quotes.get(sym)
                if snap is not None and now - snap.fetched_at <= QUOTE_TTL:
                    found[sym] = snap
                else:
                    if snap is not None:
                        found[sym] = snap  # serve the older value while it refreshes
                    pending.append(sym)
                    if sym not in self._queued:
                        self._queued.add(sym)
                        self._queue.append(sym)
            self._ensure_worker()
            history: dict[str, list] = {}
            history_pending: list[str] = []
            for sym in symbols:
                entry = self._history.get(sym)
                if entry is not None:
                    history[sym] = entry[1]
                if entry is None or now - entry[0] > HISTORY_TTL:
                    history_pending.append(sym)
            if history_pending and not self._history_busy:
                self._history_busy = True
                threading.Thread(
                    target=self._load_history, args=(history_pending,), daemon=True
                ).start()
            return CacheState(
                constituents=None,
                constituents_error=None,
                quotes=found,
                pending=pending,
                history=history,
                history_pending=history_pending,
            )

    def _load_history(self, symbols: list[str]) -> None:
        """Batched daily closes, HISTORY_BATCH symbols per yfinance call."""
        try:
            for i in range(0, len(symbols), HISTORY_BATCH):
                chunk = symbols[i : i + HISTORY_BATCH]
                got = self._fetch_history(chunk)
                now = self._now()
                with self._lock:
                    for sym, closes in got.items():
                        self._history[sym] = (now, closes)
                for sym, closes in got.items():
                    self._persist_history(sym, closes, now)
        finally:
            with self._lock:
                self._history_busy = False

    def _ensure_worker(self) -> None:
        if self._worker is None or not self._worker.is_alive():
            self._worker = threading.Thread(target=self._drain, daemon=True)
            self._worker.start()

    def _drain(self) -> None:
        while True:
            with self._lock:
                if not self._queue:
                    return
                sym = self._queue.popleft()
            try:
                fields = self._fetch_fast_info(sym)
                snap = qs.snapshot(sym, fields, self._now())
                if snap.last is not None:
                    with self._lock:
                        self._quotes[sym] = snap
                    self._persist_quote(snap)
            finally:
                with self._lock:
                    self._queued.discard(sym)
            self._sleep(qs.DELAY_S)
