"""Tests for fast vs strong model routing logic."""

from gemini_gateway.config import GatewayConfig
from gemini_gateway.models import ChatMessage, GatewayRequest
from gemini_gateway.router import ModelRouter


def test_routes_simple_short_prompt_to_fast() -> None:
    cfg = GatewayConfig()
    router = ModelRouter(cfg)
    decision = router.route(GatewayRequest(prompt="What is the capital of Japan?"))
    assert decision.tier == "fast"
    assert decision.model == cfg.fast_model
    assert decision.score < cfg.complexity_threshold


def test_routes_complex_architecture_and_code_to_strong() -> None:
    cfg = GatewayConfig()
    router = ModelRouter(cfg)
    prompt = (
        "Analyze the concurrency deadlock and race condition in this distributed lock manager, "
        "explain the root cause, and refactor the algorithm:\n"
        "```python\nasync def acquire():\n    pass\n```"
    )
    decision = router.route(GatewayRequest(prompt=prompt))
    assert decision.tier == "strong"
    assert decision.model == cfg.strong_model
    assert decision.score >= cfg.complexity_threshold


def test_routes_long_prompt_and_high_thinking_to_strong() -> None:
    cfg = GatewayConfig(long_prompt_tokens=200)
    router = ModelRouter(cfg)

    long_prompt = " ".join(["token"] * 250)
    long_decision = router.route(GatewayRequest(prompt=long_prompt))
    assert long_decision.tier == "strong"

    thinking_decision = router.route(
        GatewayRequest(prompt="Summarize this note.", thinking_level="high")
    )
    assert thinking_decision.tier == "strong"
    assert "thinking_level:high" in thinking_decision.signals


def test_explicit_tier_and_model_overrides() -> None:
    cfg = GatewayConfig()
    router = ModelRouter(cfg)

    assert router.route(GatewayRequest(prompt="Hi", model="strong")).model == cfg.strong_model
    assert router.route(GatewayRequest(prompt="Analyze deeply", model="fast")).model == cfg.fast_model

    explicit = router.route(GatewayRequest(prompt="Hi", model="gemini-3.5-flash-lite"))
    assert explicit.tier == "explicit"
    assert explicit.model == "gemini-3.5-flash-lite"


def test_length_and_llm_hybrid_routing_strategies() -> None:
    cfg = GatewayConfig(routing_strategy="length", long_prompt_tokens=10)
    router = ModelRouter(cfg)
    assert router.route(GatewayRequest(prompt="short")).tier == "fast"
    assert router.route(GatewayRequest(prompt="one two three four five six seven eight nine ten eleven")).tier == "strong"

    # Borderline score (0.52 = base 0.10 + code 0.22 + medium_prompt 0.20) triggers hybrid classifier
    hybrid_cfg = GatewayConfig(
        routing_strategy="llm_hybrid",
        complexity_threshold=0.55,
        long_prompt_tokens=40,
    )
    hybrid_router = ModelRouter(hybrid_cfg, llm_classifier=lambda _txt: "STRONG")
    borderline = GatewayRequest(
        messages=[ChatMessage(role="user", content="```py\nx = 1\n``` " + ("word " * 20))]
    )
    decision = hybrid_router.route(borderline)
    assert decision.tier == "strong"
    assert "llm_classifier:strong" in decision.signals

    # Classifier errors degrade safely back to heuristic decision
    failing_router = ModelRouter(
        hybrid_cfg,
        llm_classifier=lambda _txt: (_ for _ in ()).throw(RuntimeError("boom")),
    )
    fallback_decision = failing_router.route(borderline)
    assert fallback_decision.tier == "fast"
    assert "llm_classifier:error_fallback" in fallback_decision.signals
