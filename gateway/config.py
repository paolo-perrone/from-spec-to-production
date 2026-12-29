"""Gateway settings (SPEC.md, section 6). At deploy, environment variables fill these."""
from collections.abc import Mapping
from dataclasses import dataclass
import math
import os

_THINKING_LEVELS = frozenset({"low", "medium", "high"})


class ConfigError(Exception):
    """Raised when required gateway configuration is missing or invalid."""


def _require_str(env: Mapping[str, str], name: str) -> str:
    """Return a required non-blank string setting or raise ConfigError naming it."""
    raw = env.get(name)
    if not isinstance(raw, str) or not raw.strip():
        raise ConfigError(f"Missing or empty required config variable: {name}")
    return raw.strip()


def _parse_float(raw: str, name: str, *, allow_zero: bool) -> float:
    """Parse a finite float setting with lower-bound validation."""
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"Invalid float for {name}: {raw!r}") from exc
    if not math.isfinite(value) or (value < 0.0 if allow_zero else value <= 0.0):
        raise ConfigError(f"Invalid value for {name}: {raw!r}")
    return value


def _parse_int(raw: str, name: str) -> int:
    """Parse a non-negative integer setting."""
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"Invalid integer for {name}: {raw!r}") from exc
    if value < 0:
        raise ConfigError(f"Negative integer for {name}: {raw!r}")
    return value


def _optional_int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name)
    return default if raw is None else _parse_int(raw, name)


def _optional_float(
    env: Mapping[str, str], name: str, default: float, *, allow_zero: bool
) -> float:
    raw = env.get(name)
    return default if raw is None else _parse_float(raw, name, allow_zero=allow_zero)


def _optional_thinking(env: Mapping[str, str], name: str, default: str) -> str:
    raw = env.get(name)
    level = default if raw is None else raw
    if level not in _THINKING_LEVELS:
        raise ConfigError(
            f"Invalid thinking level for {name}: {level!r}; expected low, medium, or high"
        )
    return level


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
    retry_within_s: float = 60.0
    retry_wait_s: float = 2.0
    fast_thinking: str = "medium"          # thinking level per model, written out (SPEC.md, section 7)
    strong_thinking: str = "medium"
    thinking_allowance_tokens: int = 8192  # added to max_tokens, because thinking counts toward the cap

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "GatewayConfig":
        """Build a GatewayConfig from environment variables (SPEC.md, section 6)."""
        source = os.environ if env is None else env
        fast_model = _require_str(source, "FAST_MODEL")
        strong_model = _require_str(source, "STRONG_MODEL")
        prices = {
            fast_model: ModelPrice(
                input_per_m=_parse_float(
                    _require_str(source, "FAST_PRICE_IN"), "FAST_PRICE_IN", allow_zero=True
                ),
                output_per_m=_parse_float(
                    _require_str(source, "FAST_PRICE_OUT"), "FAST_PRICE_OUT", allow_zero=True
                ),
            ),
            strong_model: ModelPrice(
                input_per_m=_parse_float(
                    _require_str(source, "STRONG_PRICE_IN"), "STRONG_PRICE_IN", allow_zero=True
                ),
                output_per_m=_parse_float(
                    _require_str(source, "STRONG_PRICE_OUT"), "STRONG_PRICE_OUT", allow_zero=True
                ),
            ),
        }
        return cls(
            fast_model=fast_model,
            strong_model=strong_model,
            prices=prices,
            auto_strong_above_tokens=_optional_int(
                source, "AUTO_STRONG_ABOVE_TOKENS", cls.auto_strong_above_tokens
            ),
            cache_ttl_seconds=_optional_int(
                source, "CACHE_TTL_SECONDS", cls.cache_ttl_seconds
            ),
            model_timeout_s=_optional_float(
                source, "MODEL_TIMEOUT_S", cls.model_timeout_s, allow_zero=False
            ),
            retry_within_s=_optional_float(
                source, "RETRY_WITHIN_S", cls.retry_within_s, allow_zero=True
            ),
            retry_wait_s=_optional_float(
                source, "RETRY_WAIT_S", cls.retry_wait_s, allow_zero=True
            ),
            fast_thinking=_optional_thinking(source, "FAST_THINKING", cls.fast_thinking),
            strong_thinking=_optional_thinking(source, "STRONG_THINKING", cls.strong_thinking),
            thinking_allowance_tokens=_optional_int(
                source, "THINKING_ALLOWANCE_TOKENS", cls.thinking_allowance_tokens
            ),
        )


def from_env(env: Mapping[str, str] | None = None) -> GatewayConfig:
    """Build a GatewayConfig from environment variables (SPEC.md, section 6)."""
    return GatewayConfig.from_env(env)
