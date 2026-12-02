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
