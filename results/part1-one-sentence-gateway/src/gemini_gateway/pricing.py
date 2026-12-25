"""Model pricing catalog and token cost calculation utilities."""

from __future__ import annotations

from dataclasses import dataclass

from gemini_gateway.models import CostBreakdown, TokenUsage


@dataclass(frozen=True, slots=True)
class ModelPricing:
    """Per-1M-token USD pricing for a Gemini model."""

    input_per_1m: float
    output_per_1m: float
    cached_input_per_1m: float = 0.0
    long_context_threshold_tokens: int | None = None
    long_context_input_per_1m: float | None = None
    long_context_output_per_1m: float | None = None


# Standard Gemini Developer API pricing per 1M tokens (Dec 2026 rates).
# Note: gemini-3.8-flash reflects introductory pricing through Dec 31, 2026
# ($1.50 input / $7.50 output / $0.15 cached input starting Jan 1, 2027).
# Override any rate via GatewayConfig.custom_pricing or GATEWAY_PRICING_JSON.
DEFAULT_PRICING: dict[str, ModelPricing] = {
    "gemini-3.8-flash": ModelPricing(
        input_per_1m=0.75,
        output_per_1m=3.75,
        cached_input_per_1m=0.075,
    ),
    "gemini-3.5-flash-lite": ModelPricing(
        input_per_1m=0.30,
        output_per_1m=2.50,
        cached_input_per_1m=0.03,
    ),
    "gemini-3.1-pro-preview": ModelPricing(
        input_per_1m=2.00,
        output_per_1m=12.00,
        cached_input_per_1m=0.20,
        long_context_threshold_tokens=200_000,
        long_context_input_per_1m=4.00,
        long_context_output_per_1m=18.00,
    ),
    "gemini-3.1-pro-preview-customtools": ModelPricing(
        input_per_1m=2.00,
        output_per_1m=12.00,
        cached_input_per_1m=0.20,
        long_context_threshold_tokens=200_000,
        long_context_input_per_1m=4.00,
        long_context_output_per_1m=18.00,
    ),
    "gemini-3.1-pro": ModelPricing(
        input_per_1m=2.00,
        output_per_1m=12.00,
        cached_input_per_1m=0.20,
        long_context_threshold_tokens=200_000,
        long_context_input_per_1m=4.00,
        long_context_output_per_1m=18.00,
    ),
}


def _normalize_model_name(model: str) -> str:
    name = model.strip()
    if name.startswith("models/"):
        name = name[len("models/") :]
    return name


class PricingRegistry:
    """Resolves per-model token rates and calculates USD costs."""

    def __init__(self, overrides: dict[str, ModelPricing] | None = None) -> None:
        self._table: dict[str, ModelPricing] = dict(DEFAULT_PRICING)
        if overrides:
            for model_name, pricing in overrides.items():
                self._table[_normalize_model_name(model_name)] = pricing

    def get_pricing(self, model: str) -> ModelPricing | None:
        """Look up exact model pricing or longest matching prefix."""
        normalized = _normalize_model_name(model)
        if normalized in self._table:
            return self._table[normalized]

        best_match: str | None = None
        for known in self._table:
            if normalized.startswith(known) and (best_match is None or len(known) > len(best_match)):
                best_match = known
        return self._table[best_match] if best_match is not None else None

    def calculate_cost(self, model: str, usage: TokenUsage) -> CostBreakdown:
        """Compute USD cost for token usage.

        Per Gemini billing rules, thinking tokens are billed at the model's
        standard output token rate, and cached context input tokens are billed
        at the discounted cached input rate.
        """
        pricing = self.get_pricing(model)
        if pricing is None:
            return CostBreakdown()

        input_rate = pricing.input_per_1m
        output_rate = pricing.output_per_1m
        if (
            pricing.long_context_threshold_tokens is not None
            and usage.prompt_tokens > pricing.long_context_threshold_tokens
        ):
            if pricing.long_context_input_per_1m is not None:
                input_rate = pricing.long_context_input_per_1m
            if pricing.long_context_output_per_1m is not None:
                output_rate = pricing.long_context_output_per_1m

        cached_tokens = max(0, min(usage.cached_input_tokens, usage.prompt_tokens))
        uncached_input_tokens = max(0, usage.prompt_tokens - cached_tokens)
        billable_output_tokens = max(0, usage.output_tokens) + max(0, usage.thinking_tokens)

        input_cost = (uncached_input_tokens / 1_000_000) * input_rate
        cached_input_cost = (cached_tokens / 1_000_000) * pricing.cached_input_per_1m
        output_cost = (billable_output_tokens / 1_000_000) * output_rate
        total_cost = input_cost + cached_input_cost + output_cost

        return CostBreakdown(
            input_cost_usd=round(input_cost, 8),
            cached_input_cost_usd=round(cached_input_cost, 8),
            output_cost_usd=round(output_cost, 8),
            total_cost_usd=round(total_cost, 8),
        )

    def estimate_routing_savings(
        self,
        chosen_model: str,
        strong_model: str,
        usage: TokenUsage,
        actual_cost_usd: float,
    ) -> float:
        """Estimate USD saved by routing to a cheaper model instead of strong_model."""
        if _normalize_model_name(chosen_model) == _normalize_model_name(strong_model):
            return 0.0
        strong_cost = self.calculate_cost(strong_model, usage).total_cost_usd
        return round(max(0.0, strong_cost - actual_cost_usd), 8)
