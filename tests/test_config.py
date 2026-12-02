"""Build 1: config from environment variables (SPEC.md, section 6)."""
import pytest

ENV = {
    "FAST_MODEL": "fast-model",
    "STRONG_MODEL": "strong-model",
    "FAST_PRICE_IN": "1.0",
    "FAST_PRICE_OUT": "2.0",
    "STRONG_PRICE_IN": "10.0",
    "STRONG_PRICE_OUT": "20.0",
}


def test_from_env_reads_models_and_prices():
    from gateway.config import from_env

    config = from_env(ENV)
    assert config.fast_model == "fast-model"
    assert config.strong_model == "strong-model"
    assert config.prices["strong-model"].output_per_m == 20.0


def test_from_env_keeps_the_defaults_and_applies_overrides():
    from gateway.config import from_env

    assert from_env(ENV).cache_ttl_seconds == 3600
    assert from_env({**ENV, "AUTO_STRONG_ABOVE_TOKENS": "500"}).auto_strong_above_tokens == 500
    assert from_env({**ENV, "MODEL_TIMEOUT_S": "5"}).model_timeout_s == 5.0


def test_from_env_sets_each_models_thinking_level_and_the_allowance():
    from gateway.config import ConfigError, from_env

    config = from_env(ENV)
    assert (config.fast_thinking, config.strong_thinking) == ("medium", "medium")
    assert config.thinking_allowance_tokens == 8192
    tuned = from_env({**ENV, "FAST_THINKING": "low", "STRONG_THINKING": "high", "THINKING_ALLOWANCE_TOKENS": "2048"})
    assert (tuned.fast_thinking, tuned.strong_thinking, tuned.thinking_allowance_tokens) == ("low", "high", 2048)
    with pytest.raises(ConfigError, match="STRONG_THINKING"):
        from_env({**ENV, "STRONG_THINKING": "medum"})


def test_a_missing_variable_fails_at_start_and_names_it():
    from gateway.config import ConfigError, from_env

    env = {k: v for k, v in ENV.items() if k != "STRONG_PRICE_OUT"}
    with pytest.raises(ConfigError, match="STRONG_PRICE_OUT"):
        from_env(env)
