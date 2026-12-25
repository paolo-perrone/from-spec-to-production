"""Persistent SHA-256 request cache with TTL expiration and LRU eviction."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from gemini_gateway.models import GatewayRequest, TokenUsage


def _normalize_text(text: str) -> str:
    return text.replace("\r\n", "\n").strip()


def build_cache_key(request: GatewayRequest, resolved_model: str) -> str:
    """Build a deterministic SHA-256 key from normalized request fields and target model."""
    system_instruction, turns = request.normalized_turns()
    canonical_payload = {
        "model": resolved_model.strip(),
        "system_instruction": _normalize_text(system_instruction) if system_instruction else None,
        "turns": [
            {"role": turn.role, "content": _normalize_text(turn.content)}
            for turn in turns
        ],
        "temperature": request.temperature,
        "max_output_tokens": request.max_output_tokens,
        "top_p": request.top_p,
        "response_mime_type": request.response_mime_type,
        "thinking_level": request.thinking_level,
    }
    serialized = json.dumps(canonical_payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class CacheEntry:
    """Cached response payload retrieved from SQLite."""

    cache_key: str
    model: str
    text: str
    usage: TokenUsage
    finish_reason: str | None
    original_cost_usd: float
    hit_count: int


class ResponseCache:
    """SQLite-backed response cache supporting TTL expiry and LRU eviction."""

    def __init__(
        self,
        db_path: str = "data/gateway.db",
        ttl_seconds: int = 3600,
        max_entries: int = 1000,
    ) -> None:
        self._db_path = db_path
        self._ttl_seconds = ttl_seconds
        self._max_entries = max_entries
        self._lock = threading.Lock()

        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)

        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.execute("PRAGMA busy_timeout=5000")
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS response_cache (
                    cache_key TEXT PRIMARY KEY,
                    model TEXT NOT NULL,
                    response_text TEXT NOT NULL,
                    usage_json TEXT NOT NULL,
                    finish_reason TEXT,
                    original_cost_usd REAL NOT NULL,
                    created_at REAL NOT NULL,
                    expires_at REAL NOT NULL,
                    last_accessed_at REAL NOT NULL,
                    hit_count INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_cache_expires_at ON response_cache(expires_at)"
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_cache_lru ON response_cache(last_accessed_at)"
            )
            self._conn.commit()

    def get(self, cache_key: str, *, now: float | None = None) -> CacheEntry | None:
        """Fetch a valid cached entry or None if absent/expired."""
        current_time = time.time() if now is None else now
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM response_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
            if row is None:
                return None

            if current_time > float(row["expires_at"]):
                self._conn.execute(
                    "DELETE FROM response_cache WHERE cache_key = ?",
                    (cache_key,),
                )
                self._conn.commit()
                return None

            new_hits = int(row["hit_count"]) + 1
            self._conn.execute(
                """
                UPDATE response_cache
                SET last_accessed_at = ?, hit_count = ?
                WHERE cache_key = ?
                """,
                (current_time, new_hits, cache_key),
            )
            self._conn.commit()

        return CacheEntry(
            cache_key=row["cache_key"],
            model=row["model"],
            text=row["response_text"],
            usage=TokenUsage.model_validate_json(row["usage_json"]),
            finish_reason=row["finish_reason"],
            original_cost_usd=float(row["original_cost_usd"]),
            hit_count=new_hits,
        )

    def set(
        self,
        cache_key: str,
        *,
        model: str,
        text: str,
        usage: TokenUsage,
        finish_reason: str | None,
        original_cost_usd: float,
        now: float | None = None,
    ) -> None:
        """Store a response and enforce TTL/max_entries limits."""
        if self._ttl_seconds <= 0 or self._max_entries <= 0:
            return

        current_time = time.time() if now is None else now
        expires_at = current_time + self._ttl_seconds
        usage_json = usage.model_dump_json()

        with self._lock:
            self._conn.execute(
                """
                INSERT INTO response_cache (
                    cache_key, model, response_text, usage_json, finish_reason,
                    original_cost_usd, created_at, expires_at, last_accessed_at, hit_count
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                ON CONFLICT(cache_key) DO UPDATE SET
                    model = excluded.model,
                    response_text = excluded.response_text,
                    usage_json = excluded.usage_json,
                    finish_reason = excluded.finish_reason,
                    original_cost_usd = excluded.original_cost_usd,
                    created_at = excluded.created_at,
                    expires_at = excluded.expires_at,
                    last_accessed_at = excluded.last_accessed_at,
                    hit_count = 0
                """,
                (
                    cache_key,
                    model,
                    text,
                    usage_json,
                    finish_reason,
                    original_cost_usd,
                    current_time,
                    expires_at,
                    current_time,
                ),
            )

            # Evict expired rows first, then LRU entries if capacity exceeded.
            self._conn.execute(
                "DELETE FROM response_cache WHERE expires_at < ?",
                (current_time,),
            )
            count_row = self._conn.execute("SELECT COUNT(*) AS cnt FROM response_cache").fetchone()
            total = int(count_row["cnt"])
            if total > self._max_entries:
                excess = total - self._max_entries
                self._conn.execute(
                    """
                    DELETE FROM response_cache
                    WHERE cache_key IN (
                        SELECT cache_key FROM response_cache
                        ORDER BY last_accessed_at ASC
                        LIMIT ?
                    )
                    """,
                    (excess,),
                )
            self._conn.commit()

    def clear(self, *, expired_only: bool = False, now: float | None = None) -> int:
        """Delete cached responses and return number of removed entries."""
        current_time = time.time() if now is None else now
        with self._lock:
            if expired_only:
                cursor = self._conn.execute(
                    "DELETE FROM response_cache WHERE expires_at < ?",
                    (current_time,),
                )
            else:
                cursor = self._conn.execute("DELETE FROM response_cache")
            self._conn.commit()
            return cursor.rowcount

    def stats(self, *, now: float | None = None) -> dict[str, int]:
        """Return cache size and hit counts."""
        current_time = time.time() if now is None else now
        with self._lock:
            row = self._conn.execute(
                """
                SELECT
                    COUNT(*) AS entries,
                    COALESCE(SUM(CASE WHEN expires_at < ? THEN 1 ELSE 0 END), 0) AS expired_entries,
                    COALESCE(SUM(hit_count), 0) AS total_hits
                FROM response_cache
                """,
                (current_time,),
            ).fetchone()
        return {
            "entries": int(row["entries"]),
            "expired_entries": int(row["expired_entries"]),
            "total_hits": int(row["total_hits"]),
        }

    def close(self) -> None:
        with self._lock:
            self._conn.close()
