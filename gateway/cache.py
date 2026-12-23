"""In-memory TTL cache (SPEC.md, section 3)."""
from typing import Any


class Cache:
    """Per-instance in-memory exact-match TTL cache."""

    def __init__(self, ttl_seconds: int | float, clock) -> None:
        self.ttl_seconds = ttl_seconds
        self.clock = clock
        self._entries: dict[Any, tuple[str, float]] = {}

    def get(self, key: Any) -> str | None:
        """Return cached text for ``key`` if present and unexpired, else ``None``."""
        entry = self._entries.get(key)
        if entry is None:
            return None
        text, expires_at = entry
        if self.clock() >= expires_at:
            self._entries.pop(key, None)  # another thread may have dropped it first
            return None
        return text

    def put(self, key: Any, text: str) -> None:
        """Store ``text`` under ``key`` with a fresh TTL measured from now."""
        self._entries[key] = (text, self.clock() + self.ttl_seconds)
