"""Model routing and token estimation (SPEC.md, section 2)."""
import math

from gateway.config import GatewayConfig


def estimate_tokens(text: str) -> int:
    return math.ceil(len(text) / 4)


def choose_model(quality: str, prompt: str, config: GatewayConfig) -> str:
    if quality == "fast":
        return config.fast_model
    if quality == "best":
        return config.strong_model
    if quality == "auto":
        if estimate_tokens(prompt) > config.auto_strong_above_tokens:
            return config.strong_model
        return config.fast_model
    raise ValueError(f"unknown quality: {quality!r}")


def other_model(model: str, config: GatewayConfig) -> str:
    if model == config.fast_model:
        return config.strong_model
    if model == config.strong_model:
        return config.fast_model
    raise ValueError(f"unknown model: {model!r}")
