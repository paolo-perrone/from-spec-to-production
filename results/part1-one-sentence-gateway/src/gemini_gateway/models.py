"""Core Pydantic schemas for requests, routing, usage, and responses."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


class ChatMessage(BaseModel):
    """Single conversation turn accepted by the gateway."""

    role: Literal["system", "user", "assistant", "model"]
    content: str


class GatewayRequest(BaseModel):
    """Normalized generation request accepted by the gateway."""

    prompt: str | None = None
    messages: list[ChatMessage] | None = None
    system_instruction: str | None = None
    model: str = "auto"
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    max_output_tokens: int | None = Field(default=None, gt=0)
    top_p: float | None = Field(default=None, ge=0.0, le=1.0)
    response_mime_type: str | None = None
    thinking_level: Literal["minimal", "low", "medium", "high", "xhigh"] | None = None
    use_cache: bool = True
    routing_strategy: Literal["heuristic", "length", "fast_only", "strong_only", "llm_hybrid"] | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_prompt_or_messages(self) -> GatewayRequest:
        if (self.prompt is None or not self.prompt.strip()) and not self.messages:
            raise ValueError("Either a non-empty 'prompt' or non-empty 'messages' list is required.")
        return self

    def normalized_turns(self) -> tuple[str | None, list[ChatMessage]]:
        """Return merged system instruction and non-system chat turns."""
        system_parts: list[str] = []
        if self.system_instruction and self.system_instruction.strip():
            system_parts.append(self.system_instruction.strip())

        turns: list[ChatMessage] = []
        if self.messages:
            for msg in self.messages:
                if msg.role == "system":
                    if msg.content.strip():
                        system_parts.append(msg.content.strip())
                else:
                    role: Literal["user", "model"] = "model" if msg.role in ("assistant", "model") else "user"
                    turns.append(ChatMessage(role=role, content=msg.content))
        elif self.prompt is not None:
            turns.append(ChatMessage(role="user", content=self.prompt))

        merged_system = "\n\n".join(system_parts) if system_parts else None
        return merged_system, turns

    def combined_user_text(self) -> str:
        """Return concatenated user/context text used for routing analysis."""
        system_inst, turns = self.normalized_turns()
        parts: list[str] = []
        if system_inst:
            parts.append(system_inst)
        for turn in turns:
            parts.append(turn.content)
        return "\n".join(parts)


class TokenUsage(BaseModel):
    """Token consumption metrics extracted from Gemini usage_metadata."""

    prompt_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    total_tokens: int = 0


class CostBreakdown(BaseModel):
    """Monetary cost breakdown in USD."""

    input_cost_usd: float = 0.0
    cached_input_cost_usd: float = 0.0
    output_cost_usd: float = 0.0
    total_cost_usd: float = 0.0


class RoutingDecision(BaseModel):
    """Explains which model tier/model was chosen and why."""

    tier: Literal["fast", "strong", "explicit"]
    model: str
    reason: str
    score: float = Field(ge=0.0, le=1.0)
    signals: list[str] = Field(default_factory=list)


class GatewayResponse(BaseModel):
    """Full response returned by the gateway."""

    request_id: str
    text: str
    model: str
    route: RoutingDecision
    cache_hit: bool
    cache_key: str | None = None
    usage: TokenUsage
    cost_usd: float
    saved_cost_usd: float = 0.0
    routing_savings_usd: float = 0.0
    latency_ms: float
    finish_reason: str | None = None


class ModelStats(BaseModel):
    """Per-model aggregated usage and cost metrics."""

    model: str
    requests: int
    cache_hits: int
    total_tokens: int
    cost_usd: float
    saved_cost_usd: float


class GatewayStats(BaseModel):
    """Aggregated gateway cost, routing, and cache metrics."""

    total_requests: int
    ok_requests: int
    error_requests: int
    cache_hits: int
    cache_misses: int
    cache_hit_rate: float
    fast_requests: int
    strong_requests: int
    explicit_requests: int
    total_prompt_tokens: int
    total_cached_input_tokens: int
    total_output_tokens: int
    total_thinking_tokens: int
    total_tokens: int
    total_cost_usd: float
    total_cache_savings_usd: float
    total_routing_savings_usd: float
    total_estimated_savings_usd: float
    avg_latency_ms: float
    by_model: dict[str, ModelStats] = Field(default_factory=dict)
