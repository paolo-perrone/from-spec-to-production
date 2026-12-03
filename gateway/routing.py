"""Model routing (SPEC.md, section 2). Part 2 placeholder; Part 3 replaces the inside."""


def estimate_tokens(text: str) -> int:
    """Estimate token count for a text string."""
    return 0


def choose_model(quality: str, prompt: str, config) -> str:
    """Placeholder: always choose the fast model."""
    return config.fast_model


def other_model(model: str, config) -> str:
    """Return the fallback model opposite the given model."""
    return config.strong_model if model == config.fast_model else config.fast_model
