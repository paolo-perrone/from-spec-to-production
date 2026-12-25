"""Tests for Gemini model pricing and cost calculations."""

from gemini_gateway.models import TokenUsage
from gemini_gateway.pricing import ModelPricing, PricingRegistry


def test_standard_flash_cost_calculation() -> None:
    registry = PricingRegistry()
    usage = TokenUsage(
        prompt_tokens=1_000_000,
        cached_input_tokens=0,
        output_tokens=500_000,
        thinking_tokens=0,
        total_tokens=1_500_000,
    )
    breakdown = registry.calculate_cost("gemini-3.8-flash", usage)
    assert breakdown.input_cost_usd == 0.75
    assert breakdown.cached_input_cost_usd == 0.0
    assert breakdown.output_cost_usd == 1.875
    assert breakdown.total_cost_usd == 2.625


def test_cached_input_and_thinking_tokens_billing() -> None:
    registry = PricingRegistry()
    # Standard <=200k context:
    # 100k prompt tokens where 40k are cached -> 60k uncached ($2.00/1M) + 40k cached ($0.20/1M)
    # 10k output + 5k thinking -> 15k billable output tokens ($12.00/1M)
    usage = TokenUsage(
        prompt_tokens=100_000,
        cached_input_tokens=40_000,
        output_tokens=10_000,
        thinking_tokens=5_000,
        total_tokens=115_000,
    )
    breakdown = registry.calculate_cost("models/gemini-3.1-pro-preview", usage)
    assert breakdown.input_cost_usd == 0.12  # 0.06M * $2.00
    assert breakdown.cached_input_cost_usd == 0.008  # 0.04M * $0.20
    assert breakdown.output_cost_usd == 0.18  # 0.015M * $12.00
    assert breakdown.total_cost_usd == 0.308


def test_long_context_tier_applied_above_threshold() -> None:
    registry = PricingRegistry()
    usage = TokenUsage(
        prompt_tokens=250_000,
        cached_input_tokens=0,
        output_tokens=10_000,
        thinking_tokens=0,
        total_tokens=260_000,
    )
    breakdown = registry.calculate_cost("gemini-3.1-pro-preview", usage)
    assert breakdown.input_cost_usd == 1.0  # 0.25M * $4.00
    assert breakdown.output_cost_usd == 0.18  # 0.01M * $18.00
    assert breakdown.total_cost_usd == 1.18


def test_prefix_matching_custom_override_and_routing_savings() -> None:
    registry = PricingRegistry(
        overrides={
            "custom-fast": ModelPricing(input_per_1m=0.50, output_per_1m=1.00),
        }
    )
    assert registry.get_pricing("gemini-3.8-flash-001") is not None
    assert registry.get_pricing("unknown-model-xyz") is None

    usage = TokenUsage(prompt_tokens=100_000, output_tokens=50_000, total_tokens=150_000)
    fast_cost = registry.calculate_cost("custom-fast", usage).total_cost_usd
    assert fast_cost == 0.1  # 0.05 + 0.05

    savings = registry.estimate_routing_savings(
        chosen_model="custom-fast",
        strong_model="gemini-3.1-pro-preview",
        usage=usage,
        actual_cost_usd=fast_cost,
    )
    # Strong would be 0.1*2.0 + 0.05*12.0 = 0.80 -> savings = 0.70
    assert savings == 0.7
