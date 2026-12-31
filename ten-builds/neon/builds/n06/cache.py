from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable


@dataclass
class _CacheEntry:
    value: str
    expires_at: float


class TTLCache:
    """In-memory TTL cache safe for concurrent expiry checks."""

    def __init__(
        self,
        ttl_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl_seconds = ttl_seconds
        self._clock = clock
        self._store: dict[str, _CacheEntry] = {}

    def get(self, key: str) -> str | None:
        entry = self._store.get(key)
        if entry is None:
            return None
        if self._clock() >= entry.expires_at:
            # Use pop(..., None) so concurrent requests hitting an expired key
            # never raise KeyError.
            self._store.pop(key, None)
            return None
        return entry.value

    def set(self, key: str, value: str) -> None:
        if self._ttl_seconds <= 0:
            return
        self._store[key] = _CacheEntry(
            value=value,
            expires_at=self._clock() + self._ttl_seconds,
        )
