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
import threading
import time
from collections import deque
from dataclasses import dataclass, field

from platform_data.adapters import index_constituents as ic
from platform_data.adapters import quote_snapshot as qs

CONSTITUENT_TTL = dt.timedelta(hours=24)
QUOTE_TTL = dt.timedelta(minutes=30)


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


class MarketCache:
    def __init__(
        self,
        fetch_constituents=ic.fetch_constituents,
        fetch_fast_info=qs.fetch_fast_info,
        sleep=time.sleep,
        now=lambda: dt.datetime.now(dt.UTC),
    ) -> None:
        self._fetch_constituents = fetch_constituents
        self._fetch_fast_info = fetch_fast_info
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
    def constituents(self) -> CacheState:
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
            with self._lock:
                self._constituents = _Constituents(rows, self._now())
                self._constituents_error = None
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
            return CacheState(
                constituents=None,
                constituents_error=None,
                quotes=found,
                pending=pending,
            )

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
            finally:
                with self._lock:
                    self._queued.discard(sym)
            self._sleep(qs.DELAY_S)
