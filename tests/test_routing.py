"""Part 3, routing agent: which model answers (SPEC.md, section 2)."""
from conftest import FAST, STRONG, generate


def test_fast_quality_uses_the_fast_model(client):
    assert generate(client, quality="fast").json()["model"] == FAST


def test_best_quality_uses_the_strong_model(client):
    assert generate(client, quality="best").json()["model"] == STRONG


def test_auto_sends_a_short_prompt_to_the_fast_model(client):
    assert generate(client, "x" * 400, quality="auto").json()["model"] == FAST


def test_auto_sends_a_long_prompt_to_the_strong_model(client):
    assert generate(client, "x" * 8004, quality="auto").json()["model"] == STRONG


def test_auto_keeps_a_prompt_at_exactly_the_limit_on_the_fast_model(client):
    assert generate(client, "x" * 8000, quality="auto").json()["model"] == FAST


def test_a_failing_fast_model_falls_back_to_the_strong_model(client, backend):
    backend.failing = {FAST}
    body = generate(client, quality="fast").json()
    assert body["model"] == STRONG
    assert body["fallback"] is True


def test_token_estimate_is_characters_over_four_rounded_up():
    from gateway.routing import estimate_tokens

    assert estimate_tokens("") == 0
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("abcde") == 2


def test_routing_exposes_the_two_functions_app_py_calls(config):
    from gateway.routing import choose_model, other_model

    assert choose_model("best", "hi", config) == STRONG
    assert other_model(FAST, config) == STRONG
    assert other_model(STRONG, config) == FAST


def test_fast_quality_keeps_a_long_prompt_on_the_fast_model(client):
    assert generate(client, "x" * 8004, quality="fast").json()["model"] == FAST


def test_best_quality_keeps_a_long_prompt_on_the_strong_model(client):
    assert generate(client, "x" * 8004, quality="best").json()["model"] == STRONG


def test_auto_uses_configured_auto_strong_above_tokens_threshold():
    from gateway.config import GatewayConfig, ModelPrice
    from gateway.routing import choose_model

    prices = {
        FAST: ModelPrice(input_per_m=1.0, output_per_m=2.0),
        STRONG: ModelPrice(input_per_m=10.0, output_per_m=20.0),
    }
    low_limit = GatewayConfig(
        fast_model=FAST, strong_model=STRONG, prices=prices, auto_strong_above_tokens=10
    )
    high_limit = GatewayConfig(
        fast_model=FAST, strong_model=STRONG, prices=prices, auto_strong_above_tokens=3000
    )

    assert choose_model("auto", "x" * 40, low_limit) == FAST
    assert choose_model("auto", "x" * 41, low_limit) == STRONG
    assert choose_model("auto", "x" * 8004, high_limit) == FAST
    assert choose_model("auto", "x" * 12004, high_limit) == STRONG


def test_auto_sends_first_character_past_limit_to_the_strong_model(client):
    assert generate(client, "x" * 8001, quality="auto").json()["model"] == STRONG


def test_token_estimate_rounds_up_all_remainders_and_short_strings():
    from gateway.routing import estimate_tokens

    assert estimate_tokens("a") == 1
    assert estimate_tokens("ab") == 1
    assert estimate_tokens("abc") == 1
    assert estimate_tokens("abcdef") == 2
    assert estimate_tokens("abcdefg") == 2
    assert estimate_tokens("abcdefgh") == 2


def test_token_estimate_counts_whitespace_characters():
    from gateway.routing import estimate_tokens

    assert estimate_tokens("    ") == 1
    assert estimate_tokens("a   b") == 2


def test_choose_model_uses_configured_model_names():
    from gateway.config import GatewayConfig, ModelPrice
    from gateway.routing import choose_model

    custom_config = GatewayConfig(
        fast_model="custom-fast",
        strong_model="custom-strong",
        prices={
            "custom-fast": ModelPrice(input_per_m=1.0, output_per_m=2.0),
            "custom-strong": ModelPrice(input_per_m=10.0, output_per_m=20.0),
        },
    )

    assert choose_model("fast", "hi", custom_config) == "custom-fast"
    assert choose_model("best", "hi", custom_config) == "custom-strong"
    assert choose_model("auto", "hi", custom_config) == "custom-fast"
    assert choose_model("auto", "x" * 8004, custom_config) == "custom-strong"


def test_other_model_uses_configured_model_names():
    from gateway.config import GatewayConfig, ModelPrice
    from gateway.routing import other_model

    custom_config = GatewayConfig(
        fast_model="custom-fast",
        strong_model="custom-strong",
        prices={
            "custom-fast": ModelPrice(input_per_m=1.0, output_per_m=2.0),
            "custom-strong": ModelPrice(input_per_m=10.0, output_per_m=20.0),
        },
    )

    assert other_model("custom-fast", custom_config) == "custom-strong"
    assert other_model("custom-strong", custom_config) == "custom-fast"
