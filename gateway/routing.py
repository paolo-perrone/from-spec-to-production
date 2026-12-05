"""Model routing (SPEC.md, section 2)."""
import math


def estimate_tokens(text: str) -> int:
    """Estimate token count for a text string as ceil(characters / 4)."""
    return math.ceil(len(text) / 4)


def choose_model(quality: str, prompt: str, config) -> str:
    """Choose the primary model based on quality and estimated prompt tokens."""
    if quality == "fast":
        return config.fast_model
    if quality == "best":
        return config.strong_model
    if estimate_tokens(prompt) > config.auto_strong_above_tokens:
        return config.strong_model
    return config.fast_model


def other_model(model: str, config) -> str:
    """Return the fallback model opposite the given model."""
    return config.strong_model if model == config.fast_model else config.fast_model
