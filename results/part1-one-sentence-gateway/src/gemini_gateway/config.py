"""Configuration management for the Gemini LLM gateway."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Literal

from gemini_gateway.pricing import ModelPricing


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(slots=True)
class GatewayConfig:
    """Runtime settings for routing, caching, Gemini access, and cost logging."""

    api_key: str | None = None
    fast_model: str = "gemini-3.8-flash"
    strong_model: str = "gemini-3.1-pro-preview"
    routing_strategy: Literal["heuristic", "length", "fast_only", "strong_only", "llm_hybrid"] = "heuristic"
    complexity_threshold: float = 0.55
    long_prompt_tokens: int = 1500
    long_conversation_turns: int = 6
    fallback_to_strong_on_error: bool = True

    cache_enabled: bool = True
    cache_ttl_seconds: int = 3600
    cache_max_entries: int = 1000
    cache_only_deterministic: bool = False

    db_path: str = "data/gateway.db"
    jsonl_log_path: str | None = "data/cost_log.jsonl"
    mock_mode: bool = False
    custom_pricing: dict[str, ModelPricing] = field(default_factory=dict)

    @classmethod
    def from_env(cls) -> GatewayConfig:
        """Load configuration from environment variables."""
        custom_pricing: dict[str, ModelPricing] = {}
        raw_pricing = os.getenv("GATEWAY_PRICING_JSON")
        if raw_pricing:
            parsed = json.loads(raw_pricing)
            for model_name, rates in parsed.items():
                custom_pricing[model_name] = ModelPricing(**rates)

        api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        strategy = os.getenv("GATEWAY_ROUTING_STRATEGY", "heuristic")
        if strategy not in {"heuristic", "length", "fast_only", "strong_only", "llm_hybrid"}:
            raise ValueError(f"Unsupported GATEWAY_ROUTING_STRATEGY: {strategy!r}")

        jsonl_path = os.getenv("GATEWAY_JSONL_LOG_PATH", "data/cost_log.jsonl")
        if jsonl_path == "":
            jsonl_path = None

        return cls(
            api_key=api_key,
            fast_model=os.getenv("GATEWAY_FAST_MODEL", "gemini-3.8-flash"),
            strong_model=os.getenv("GATEWAY_STRONG_MODEL", "gemini-3.1-pro-preview"),
            routing_strategy=strategy,  # type: ignore[arg-type]
            complexity_threshold=float(os.getenv("GATEWAY_COMPLEXITY_THRESHOLD", "0.55")),
            long_prompt_tokens=int(os.getenv("GATEWAY_LONG_PROMPT_TOKENS", "1500")),
            long_conversation_turns=int(os.getenv("GATEWAY_LONG_CONVERSATION_TURNS", "6")),
            fallback_to_strong_on_error=_parse_bool(os.getenv("GATEWAY_FALLBACK_TO_STRONG"), True),
            cache_enabled=_parse_bool(os.getenv("GATEWAY_CACHE_ENABLED"), True),
            cache_ttl_seconds=int(os.getenv("GATEWAY_CACHE_TTL_SECONDS", "3600")),
            cache_max_entries=int(os.getenv("GATEWAY_CACHE_MAX_ENTRIES", "1000")),
            cache_only_deterministic=_parse_bool(os.getenv("GATEWAY_CACHE_ONLY_DETERMINISTIC"), False),
            db_path=os.getenv("GATEWAY_DB_PATH", "data/gateway.db"),
            jsonl_log_path=jsonl_path,
            mock_mode=_parse_bool(os.getenv("GATEWAY_MOCK_MODE"), False),
            custom_pricing=custom_pricing,
        )
