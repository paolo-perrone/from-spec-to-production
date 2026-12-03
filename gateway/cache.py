"""In-memory TTL cache (SPEC.md, section 3). Part 2 placeholder; Part 3 replaces the inside."""


class Cache:
    """Placeholder cache that always misses."""

    def __init__(self, ttl_seconds: int, clock):
        self.ttl_seconds = ttl_seconds
        self.clock = clock

    def get(self, key):
        return None

    def put(self, key, text: str) -> None:
        return None
