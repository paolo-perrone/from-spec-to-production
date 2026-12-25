"""Core LLM gateway orchestrating routing, caching, Gemini calls, and cost logging."""

from __future__ import annotations

import time
import uuid
from typing import Any

from gemini_gateway.cache import ResponseCache, build_cache_key
from gemini_gateway.config import GatewayConfig
from gemini_gateway.ledger import CostLedger
from gemini_gateway.models import (
    GatewayRequest,
    GatewayResponse,
    GatewayStats,
    RoutingDecision,
    TokenUsage,
)
from gemini_gateway.pricing import PricingRegistry
from gemini_gateway.provider import GoogleGenAIProvider, LLMProvider, MockGeminiProvider, ProviderResult
from gemini_gateway.router import ModelRouter


class GeminiGateway:
    """High-level LLM gateway coordinating routing, caching, and cost attribution."""

    def __init__(
        self,
        config: GatewayConfig | None = None,
        *,
        provider: LLMProvider | None = None,
        router: ModelRouter | None = None,
        cache: ResponseCache | None = None,
        ledger: CostLedger | None = None,
        pricing: PricingRegistry | None = None,
    ) -> None:
        self.config = config or GatewayConfig.from_env()
        if provider is not None:
            self.provider = provider
        elif self.config.mock_mode:
            self.provider = MockGeminiProvider()
        else:
            self.provider = GoogleGenAIProvider(api_key=self.config.api_key)

        self.pricing = pricing or PricingRegistry(overrides=self.config.custom_pricing)
        self.cache = cache or ResponseCache(
            db_path=self.config.db_path,
            ttl_seconds=self.config.cache_ttl_seconds,
            max_entries=self.config.cache_max_entries,
        )
        self.ledger = ledger or CostLedger(
            db_path=self.config.db_path,
            jsonl_log_path=self.config.jsonl_log_path,
        )
        self.router = router or ModelRouter(
            self.config,
            llm_classifier=self._classify_borderline_prompt,
        )

    def _classify_borderline_prompt(self, combined_text: str) -> str:
        """Use the fast model as a lightweight classifier for borderline llm_hybrid routes."""
        classifier_prompt = (
            "Classify whether this request needs a FAST lightweight model or a STRONG reasoning model. "
            "Reply with exactly one word: FAST or STRONG.\n\n"
            f"Request:\n{combined_text[:2000]}"
        )
        classifier_req = GatewayRequest(
            prompt=classifier_prompt,
            model=self.config.fast_model,
            temperature=0.0,
            max_output_tokens=4,
            use_cache=False,
        )
        result = self.provider.generate(self.config.fast_model, classifier_req)
        return result.text

    def _is_cache_eligible(self, request: GatewayRequest) -> bool:
        if not self.config.cache_enabled or not request.use_cache:
            return False
        if self.config.cache_only_deterministic and request.temperature not in (None, 0.0):
            return False
        return True

    def generate(self, request: GatewayRequest) -> GatewayResponse:
        """Route, optionally serve from cache, call Gemini if needed, and log cost."""
        start = time.perf_counter()
        request_id = f"req_{uuid.uuid4().hex[:16]}"
        decision = self.router.route(request)
        cache_eligible = self._is_cache_eligible(request)
        cache_key = build_cache_key(request, decision.model) if cache_eligible else None

        if cache_key is not None:
            cached = self.cache.get(cache_key)
            if cached is not None:
                latency_ms = round((time.perf_counter() - start) * 1000, 3)
                self.ledger.record(
                    request_id=request_id,
                    route=decision,
                    cache_hit=True,
                    cache_key=cache_key,
                    usage=cached.usage,
                    cost_usd=0.0,
                    saved_cost_usd=cached.original_cost_usd,
                    routing_savings_usd=0.0,
                    latency_ms=latency_ms,
                    status="ok",
                    metadata=request.metadata,
                )
                return GatewayResponse(
                    request_id=request_id,
                    text=cached.text,
                    model=cached.model,
                    route=decision,
                    cache_hit=True,
                    cache_key=cache_key,
                    usage=cached.usage,
                    cost_usd=0.0,
                    saved_cost_usd=cached.original_cost_usd,
                    routing_savings_usd=0.0,
                    latency_ms=latency_ms,
                    finish_reason=cached.finish_reason,
                )

        result, final_decision, final_cache_key = self._execute_with_fallback(
            request=request,
            decision=decision,
            cache_eligible=cache_eligible,
            cache_key=cache_key,
            request_id=request_id,
            start=start,
        )

        cost = self.pricing.calculate_cost(final_decision.model, result.usage)
        routing_savings = self.pricing.estimate_routing_savings(
            chosen_model=final_decision.model,
            strong_model=self.config.strong_model,
            usage=result.usage,
            actual_cost_usd=cost.total_cost_usd,
        )
        latency_ms = round((time.perf_counter() - start) * 1000, 3)

        if final_cache_key is not None:
            self.cache.set(
                final_cache_key,
                model=final_decision.model,
                text=result.text,
                usage=result.usage,
                finish_reason=result.finish_reason,
                original_cost_usd=cost.total_cost_usd,
            )

        self.ledger.record(
            request_id=request_id,
            route=final_decision,
            cache_hit=False,
            cache_key=final_cache_key,
            usage=result.usage,
            cost_usd=cost.total_cost_usd,
            saved_cost_usd=0.0,
            routing_savings_usd=routing_savings,
            latency_ms=latency_ms,
            status="ok",
            metadata=request.metadata,
        )

        return GatewayResponse(
            request_id=request_id,
            text=result.text,
            model=final_decision.model,
            route=final_decision,
            cache_hit=False,
            cache_key=final_cache_key,
            usage=result.usage,
            cost_usd=cost.total_cost_usd,
            saved_cost_usd=0.0,
            routing_savings_usd=routing_savings,
            latency_ms=latency_ms,
            finish_reason=result.finish_reason,
        )

    def _execute_with_fallback(
        self,
        *,
        request: GatewayRequest,
        decision: RoutingDecision,
        cache_eligible: bool,
        cache_key: str | None,
        request_id: str,
        start: float,
    ) -> tuple[ProviderResult, RoutingDecision, str | None]:
        try:
            result = self.provider.generate(decision.model, request)
            return result, decision, cache_key
        except Exception as primary_exc:
            can_fallback = (
                self.config.fallback_to_strong_on_error
                and decision.tier == "fast"
                and decision.model != self.config.strong_model
            )
            if not can_fallback:
                self._record_error(
                    request_id=request_id,
                    decision=decision,
                    cache_key=cache_key,
                    error=primary_exc,
                    metadata=request.metadata,
                    start=start,
                )
                raise

            fallback_decision = RoutingDecision(
                tier="strong",
                model=self.config.strong_model,
                reason=f"Fallback from {decision.model} after error: {primary_exc}",
                score=decision.score,
                signals=[*decision.signals, "fallback:strong_on_error"],
            )
            fallback_cache_key = (
                build_cache_key(request, fallback_decision.model) if cache_eligible else None
            )

            # Check cache for fallback strong model before calling upstream.
            if fallback_cache_key is not None:
                cached = self.cache.get(fallback_cache_key)
                if cached is not None:
                    return (
                        ProviderResult(
                            text=cached.text,
                            usage=cached.usage,
                            finish_reason=cached.finish_reason,
                        ),
                        fallback_decision,
                        fallback_cache_key,
                    )

            try:
                result = self.provider.generate(fallback_decision.model, request)
                return result, fallback_decision, fallback_cache_key
            except Exception as fallback_exc:
                self._record_error(
                    request_id=request_id,
                    decision=fallback_decision,
                    cache_key=fallback_cache_key,
                    error=fallback_exc,
                    metadata=request.metadata,
                    start=start,
                )
                raise

    def _record_error(
        self,
        *,
        request_id: str,
        decision: RoutingDecision,
        cache_key: str | None,
        error: Exception,
        metadata: dict[str, Any],
        start: float,
    ) -> None:
        latency_ms = round((time.perf_counter() - start) * 1000, 3)
        self.ledger.record(
            request_id=request_id,
            route=decision,
            cache_hit=False,
            cache_key=cache_key,
            usage=TokenUsage(),
            cost_usd=0.0,
            saved_cost_usd=0.0,
            routing_savings_usd=0.0,
            latency_ms=latency_ms,
            status="error",
            error_message=str(error),
            metadata=metadata,
        )

    def stats(self, *, since_iso: str | None = None, model: str | None = None) -> GatewayStats:
        return self.ledger.get_stats(since_iso=since_iso, model=model)

    def logs(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        model: str | None = None,
        cache_hit: bool | None = None,
    ) -> list[dict[str, Any]]:
        return self.ledger.list_logs(limit=limit, offset=offset, model=model, cache_hit=cache_hit)

    def clear_cache(self, *, expired_only: bool = False) -> int:
        return self.cache.clear(expired_only=expired_only)

    def cache_stats(self) -> dict[str, int]:
        return self.cache.stats()

    def close(self) -> None:
        self.cache.close()
        self.ledger.close()
