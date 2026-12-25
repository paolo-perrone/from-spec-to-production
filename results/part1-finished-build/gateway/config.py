"""Gateway settings (SPEC.md, section 6). At deploy, environment variables fill these."""
from collections.abc import Mapping
from dataclasses import dataclass

VALID_THINKING_LEVELS = frozenset({"low", "medium", "high"})


class ConfigError(ValueError):
    """Raised when required configuration is missing or invalid."""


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


def _require(env: Mapping[str, str], name: str) -> str:
    value = env.get(name)
    if value is None or value == "":
        raise ConfigError(f"missing required config variable: {name}")
    return value


def _parse_float(env: Mapping[str, str], name: str, default: float | None = None) -> float:
    raw = env.get(name)
    if raw is None or raw == "":
        if default is None:
            raise ConfigError(f"missing required config variable: {name}")
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ConfigError(f"invalid float for config variable {name}: {raw!r}") from exc


def _parse_int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigError(f"invalid integer for config variable {name}: {raw!r}") from exc


def _parse_thinking(env: Mapping[str, str], name: str, default: str = "medium") -> str:
    if name not in env:
        return default
    level = env[name]
    if level not in VALID_THINKING_LEVELS:
        raise ConfigError(
            f"invalid thinking level for {name}: {level!r}; expected one of low, medium, high"
        )
    return level


def from_env(env: Mapping[str, str]) -> GatewayConfig:
    fast_model = _require(env, "FAST_MODEL")
    strong_model = _require(env, "STRONG_MODEL")
    fast_price_in = _parse_float(env, "FAST_PRICE_IN")
    fast_price_out = _parse_float(env, "FAST_PRICE_OUT")
    strong_price_in = _parse_float(env, "STRONG_PRICE_IN")
    strong_price_out = _parse_float(env, "STRONG_PRICE_OUT")
    return GatewayConfig(
        fast_model=fast_model,
        strong_model=strong_model,
        prices={
            fast_model: ModelPrice(input_per_m=fast_price_in, output_per_m=fast_price_out),
            strong_model: ModelPrice(input_per_m=strong_price_in, output_per_m=strong_price_out),
        },
        auto_strong_above_tokens=_parse_int(env, "AUTO_STRONG_ABOVE_TOKENS", 2000),
        cache_ttl_seconds=_parse_int(env, "CACHE_TTL_SECONDS", 3600),
        model_timeout_s=_parse_float(env, "MODEL_TIMEOUT_S", 20.0),
        fast_thinking=_parse_thinking(env, "FAST_THINKING", "medium"),
        strong_thinking=_parse_thinking(env, "STRONG_THINKING", "medium"),
        thinking_allowance_tokens=_parse_int(env, "THINKING_ALLOWANCE_TOKENS", 8192),
    )
