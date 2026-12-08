"""Thread-safe, client-side rate limiter (spec 05: enforced per provider).

Requests are spaced at least ``1 / per_second`` apart. :meth:`RateLimiter.acquire`
blocks until the next slot. ``clock`` and ``sleep`` are injectable so tests run
without waiting.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

from platform_data.provider import RateLimit


class RateLimiter:
    def __init__(
        self,
        limit: RateLimit,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.interval = 1.0 / limit.per_second
        self._clock = clock
        self._sleep = sleep
        self._next_slot = 0.0
        self._lock = threading.Lock()

    def acquire(self) -> float:
        """Block until a request may proceed. Returns the seconds waited."""
        with self._lock:
            now = self._clock()
            waited = 0.0
            if now < self._next_slot:
                waited = self._next_slot - now
                self._sleep(waited)
                now = self._next_slot
            self._next_slot = now + self.interval
            return waited
