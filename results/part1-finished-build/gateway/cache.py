"""In-memory exact-match TTL cache (SPEC.md, section 3)."""
import threading
import time
from collections.abc import Callable


class Cache:
    def __init__(self, ttl_seconds: float, clock: Callable[[], float] = time.monotonic):
        self._ttl_seconds = ttl_seconds
        self._clock = clock
        self._entries: dict[tuple[str, int, str], tuple[str, float]] = {}
        self._lock = threading.Lock()

    def get(self, key: tuple[str, int, str]) -> str | None:
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            text, expires_at = entry
            if self._clock() >= expires_at:
                del self._entries[key]
                return None
            return text

    def put(self, key: tuple[str, int, str], text: str) -> None:
        with self._lock:
            self._entries[key] = (text, self._clock() + self._ttl_seconds)
