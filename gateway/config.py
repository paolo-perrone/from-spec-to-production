"""Gateway settings (SPEC.md, section 6). At deploy, environment variables fill these."""
from dataclasses import dataclass


@dataclass(frozen=True)
class ModelPrice:
    input_per_m: float   # USD per million input tokens
    output_per_m: float  # USD per million output tokens


@dataclass(frozen=True)
class GatewayConfig:
    fast_model: str
    strong_model: str
    prices: dict[str, ModelPrice]
    auto_strong_above_tokens: int = 2000
    cache_ttl_seconds: int = 3600
    model_timeout_s: float = 20.0
    fast_thinking: str = "medium"          # thinking level per model, written out (SPEC.md, section 7)
    strong_thinking: str = "medium"
    thinking_allowance_tokens: int = 8192  # added to max_tokens, because thinking counts toward the cap
