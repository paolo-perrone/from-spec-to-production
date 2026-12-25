"""Persistent SQLite and JSONL cost/usage ledger for gateway requests."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from gemini_gateway.models import GatewayStats, ModelStats, RoutingDecision, TokenUsage


class CostLedger:
    """Records per-request token usage, cost, savings, and routing telemetry."""

    def __init__(self, db_path: str = "data/gateway.db", jsonl_log_path: str | None = None) -> None:
        self._db_path = db_path
        self._jsonl_path = Path(jsonl_log_path) if jsonl_log_path else None
        self._lock = threading.Lock()

        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        if self._jsonl_path is not None:
            self._jsonl_path.parent.mkdir(parents=True, exist_ok=True)

        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.execute("PRAGMA busy_timeout=5000")
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS request_logs (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    tier TEXT NOT NULL,
                    route_reason TEXT NOT NULL,
                    route_score REAL NOT NULL,
                    model TEXT NOT NULL,
                    cache_hit INTEGER NOT NULL,
                    cache_key TEXT,
                    prompt_tokens INTEGER NOT NULL,
                    cached_input_tokens INTEGER NOT NULL,
                    output_tokens INTEGER NOT NULL,
                    thinking_tokens INTEGER NOT NULL,
                    total_tokens INTEGER NOT NULL,
                    cost_usd REAL NOT NULL,
                    saved_cost_usd REAL NOT NULL,
                    routing_savings_usd REAL NOT NULL,
                    latency_ms REAL NOT NULL,
                    status TEXT NOT NULL,
                    error_message TEXT,
                    metadata_json TEXT
                )
                """
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_request_logs_created_at ON request_logs(created_at)"
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_request_logs_model ON request_logs(model)"
            )
            self._conn.commit()

    def record(
        self,
        *,
        request_id: str,
        route: RoutingDecision,
        cache_hit: bool,
        cache_key: str | None,
        usage: TokenUsage,
        cost_usd: float,
        saved_cost_usd: float,
        routing_savings_usd: float,
        latency_ms: float,
        status: str = "ok",
        error_message: str | None = None,
        metadata: dict[str, Any] | None = None,
        created_at: str | None = None,
    ) -> dict[str, Any]:
        """Persist one request record to SQLite and optional JSONL log."""
        timestamp = created_at or datetime.now(UTC).isoformat()
        metadata_json = json.dumps(metadata or {}, sort_keys=True)

        entry = {
            "id": request_id,
            "created_at": timestamp,
            "tier": route.tier,
            "route_reason": route.reason,
            "route_score": route.score,
            "model": route.model,
            "cache_hit": cache_hit,
            "cache_key": cache_key,
            "prompt_tokens": usage.prompt_tokens,
            "cached_input_tokens": usage.cached_input_tokens,
            "output_tokens": usage.output_tokens,
            "thinking_tokens": usage.thinking_tokens,
            "total_tokens": usage.total_tokens,
            "cost_usd": round(cost_usd, 8),
            "saved_cost_usd": round(saved_cost_usd, 8),
            "routing_savings_usd": round(routing_savings_usd, 8),
            "latency_ms": round(latency_ms, 3),
            "status": status,
            "error_message": error_message,
            "metadata": metadata or {},
        }

        with self._lock:
            self._conn.execute(
                """
                INSERT INTO request_logs (
                    id, created_at, tier, route_reason, route_score, model,
                    cache_hit, cache_key, prompt_tokens, cached_input_tokens,
                    output_tokens, thinking_tokens, total_tokens, cost_usd,
                    saved_cost_usd, routing_savings_usd, latency_ms, status,
                    error_message, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    request_id,
                    timestamp,
                    route.tier,
                    route.reason,
                    route.score,
                    route.model,
                    1 if cache_hit else 0,
                    cache_key,
                    usage.prompt_tokens,
                    usage.cached_input_tokens,
                    usage.output_tokens,
                    usage.thinking_tokens,
                    usage.total_tokens,
                    entry["cost_usd"],
                    entry["saved_cost_usd"],
                    entry["routing_savings_usd"],
                    entry["latency_ms"],
                    status,
                    error_message,
                    metadata_json,
                ),
            )
            self._conn.commit()

            if self._jsonl_path is not None:
                with self._jsonl_path.open("a", encoding="utf-8") as fp:
                    fp.write(json.dumps(entry, separators=(",", ":")) + "\n")

        return entry

    def list_logs(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        model: str | None = None,
        cache_hit: bool | None = None,
    ) -> list[dict[str, Any]]:
        """Return recent request logs ordered newest-first."""
        clauses: list[str] = []
        params: list[Any] = []
        if model is not None:
            clauses.append("model = ?")
            params.append(model)
        if cache_hit is not None:
            clauses.append("cache_hit = ?")
            params.append(1 if cache_hit else 0)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        query = (
            f"SELECT * FROM request_logs {where_sql} "
            "ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?"
        )
        params.extend([limit, offset])

        with self._lock:
            rows = self._conn.execute(query, params).fetchall()

        results: list[dict[str, Any]] = []
        for row in rows:
            results.append(
                {
                    "request_id": row["id"],
                    "created_at": row["created_at"],
                    "tier": row["tier"],
                    "route_reason": row["route_reason"],
                    "route_score": row["route_score"],
                    "model": row["model"],
                    "cache_hit": bool(row["cache_hit"]),
                    "cache_key": row["cache_key"],
                    "prompt_tokens": row["prompt_tokens"],
                    "cached_input_tokens": row["cached_input_tokens"],
                    "output_tokens": row["output_tokens"],
                    "thinking_tokens": row["thinking_tokens"],
                    "total_tokens": row["total_tokens"],
                    "cost_usd": row["cost_usd"],
                    "saved_cost_usd": row["saved_cost_usd"],
                    "routing_savings_usd": row["routing_savings_usd"],
                    "latency_ms": row["latency_ms"],
                    "status": row["status"],
                    "error_message": row["error_message"],
                    "metadata": json.loads(row["metadata_json"] or "{}"),
                }
            )
        return results

    def get_stats(self, *, since_iso: str | None = None, model: str | None = None) -> GatewayStats:
        """Compute aggregate usage, cache efficiency, routing, and cost metrics."""
        clauses: list[str] = []
        params: list[Any] = []
        if since_iso is not None:
            clauses.append("created_at >= ?")
            params.append(since_iso)
        if model is not None:
            clauses.append("model = ?")
            params.append(model)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        with self._lock:
            summary = self._conn.execute(
                f"""
                SELECT
                    COUNT(*) AS total_requests,
                    COALESCE(SUM(CASE WHEN status = 'ok' THEN 1 ELSE 0 END), 0) AS ok_requests,
                    COALESCE(SUM(CASE WHEN status != 'ok' THEN 1 ELSE 0 END), 0) AS error_requests,
                    COALESCE(SUM(CASE WHEN cache_hit = 1 THEN 1 ELSE 0 END), 0) AS cache_hits,
                    COALESCE(SUM(CASE WHEN cache_hit = 0 THEN 1 ELSE 0 END), 0) AS cache_misses,
                    COALESCE(SUM(CASE WHEN tier = 'fast' THEN 1 ELSE 0 END), 0) AS fast_requests,
                    COALESCE(SUM(CASE WHEN tier = 'strong' THEN 1 ELSE 0 END), 0) AS strong_requests,
                    COALESCE(SUM(CASE WHEN tier = 'explicit' THEN 1 ELSE 0 END), 0) AS explicit_requests,
                    COALESCE(SUM(prompt_tokens), 0) AS total_prompt_tokens,
                    COALESCE(SUM(cached_input_tokens), 0) AS total_cached_input_tokens,
                    COALESCE(SUM(output_tokens), 0) AS total_output_tokens,
                    COALESCE(SUM(thinking_tokens), 0) AS total_thinking_tokens,
                    COALESCE(SUM(total_tokens), 0) AS total_tokens,
                    COALESCE(SUM(cost_usd), 0.0) AS total_cost_usd,
                    COALESCE(SUM(saved_cost_usd), 0.0) AS total_cache_savings_usd,
                    COALESCE(SUM(routing_savings_usd), 0.0) AS total_routing_savings_usd,
                    COALESCE(AVG(latency_ms), 0.0) AS avg_latency_ms
                FROM request_logs
                {where_sql}
                """,
                params,
            ).fetchone()

            model_rows = self._conn.execute(
                f"""
                SELECT
                    model,
                    COUNT(*) AS requests,
                    COALESCE(SUM(CASE WHEN cache_hit = 1 THEN 1 ELSE 0 END), 0) AS cache_hits,
                    COALESCE(SUM(total_tokens), 0) AS total_tokens,
                    COALESCE(SUM(cost_usd), 0.0) AS cost_usd,
                    COALESCE(SUM(saved_cost_usd), 0.0) AS saved_cost_usd
                FROM request_logs
                {where_sql}
                GROUP BY model
                ORDER BY requests DESC
                """,
                params,
            ).fetchall()

        total_requests = int(summary["total_requests"])
        cache_hits = int(summary["cache_hits"])
        cache_hit_rate = round(cache_hits / total_requests, 4) if total_requests > 0 else 0.0
        cache_savings = round(float(summary["total_cache_savings_usd"]), 8)
        routing_savings = round(float(summary["total_routing_savings_usd"]), 8)

        by_model = {
            row["model"]: ModelStats(
                model=row["model"],
                requests=int(row["requests"]),
                cache_hits=int(row["cache_hits"]),
                total_tokens=int(row["total_tokens"]),
                cost_usd=round(float(row["cost_usd"]), 8),
                saved_cost_usd=round(float(row["saved_cost_usd"]), 8),
            )
            for row in model_rows
        }

        return GatewayStats(
            total_requests=total_requests,
            ok_requests=int(summary["ok_requests"]),
            error_requests=int(summary["error_requests"]),
            cache_hits=cache_hits,
            cache_misses=int(summary["cache_misses"]),
            cache_hit_rate=cache_hit_rate,
            fast_requests=int(summary["fast_requests"]),
            strong_requests=int(summary["strong_requests"]),
            explicit_requests=int(summary["explicit_requests"]),
            total_prompt_tokens=int(summary["total_prompt_tokens"]),
            total_cached_input_tokens=int(summary["total_cached_input_tokens"]),
            total_output_tokens=int(summary["total_output_tokens"]),
            total_thinking_tokens=int(summary["total_thinking_tokens"]),
            total_tokens=int(summary["total_tokens"]),
            total_cost_usd=round(float(summary["total_cost_usd"]), 8),
            total_cache_savings_usd=cache_savings,
            total_routing_savings_usd=routing_savings,
            total_estimated_savings_usd=round(cache_savings + routing_savings, 8),
            avg_latency_ms=round(float(summary["avg_latency_ms"]), 3),
            by_model=by_model,
        )

    def close(self) -> None:
        with self._lock:
            self._conn.close()
