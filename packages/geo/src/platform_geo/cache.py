"""Small in-process TTL cache, one per client. Only successful answers are stored."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

DEFAULT_MAX_ENTRIES = 512


class TTLCache:
    def __init__(
        self,
        *,
        max_entries: int = DEFAULT_MAX_ENTRIES,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max = max_entries
        self._clock = clock
        self._data: dict[Any, tuple[float, Any]] = {}

    def get(self, key: Any) -> Any | None:
        hit = self._data.get(key)
        if hit is None:
            return None
        expires, value = hit
        if self._clock() >= expires:
            del self._data[key]
            return None
        return value

    def set(self, key: Any, value: Any, ttl_s: float) -> None:
        if ttl_s <= 0:
            return
        if key not in self._data and len(self._data) >= self._max:
            # Drop the entry that expires first; ties go to the oldest.
            oldest = min(self._data, key=lambda k: self._data[k][0])
            del self._data[oldest]
        self._data[key] = (self._clock() + ttl_s, value)

    def __len__(self) -> int:
        return len(self._data)
