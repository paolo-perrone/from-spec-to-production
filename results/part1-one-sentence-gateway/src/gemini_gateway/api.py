"""FastAPI HTTP server exposing native and Chat-completions gateway endpoints."""

from __future__ import annotations

import time
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Header, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from gemini_gateway.config import GatewayConfig
from gemini_gateway.gateway import GeminiGateway
from gemini_gateway.models import ChatMessage, GatewayRequest, GatewayResponse
from gemini_gateway.provider import ProviderError


class ChatCompletionsRequest(BaseModel):
    """Chat-completions /v1/chat/completions payload mapped onto the Gemini gateway."""

    model: str = "auto"
    messages: list[ChatMessage] = Field(min_length=1)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    max_tokens: int | None = Field(default=None, gt=0)
    top_p: float | None = Field(default=None, ge=0.0, le=1.0)
    use_cache: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)


def _apply_gateway_headers(http_response: Response, gw_response: GatewayResponse) -> None:
    safe_reason = " ".join(gw_response.route.reason.splitlines())[:200]
    http_response.headers["X-Gateway-Request-Id"] = gw_response.request_id
    http_response.headers["X-Gateway-Model"] = gw_response.model
    http_response.headers["X-Gateway-Tier"] = gw_response.route.tier
    http_response.headers["X-Gateway-Cache"] = "HIT" if gw_response.cache_hit else "MISS"
    http_response.headers["X-Gateway-Cost-USD"] = f"{gw_response.cost_usd:.8f}"
    http_response.headers["X-Gateway-Route-Reason"] = safe_reason


def _cache_control_disables_cache(cache_control: str | None) -> bool:
    if not cache_control:
        return False
    tokens = {part.strip().lower() for part in cache_control.split(",")}
    return "no-cache" in tokens or "no-store" in tokens


def create_app(
    gateway: GeminiGateway | None = None,
    config: GatewayConfig | None = None,
) -> FastAPI:
    """Create a configured FastAPI application for the Gemini LLM gateway."""
    owns_gateway = gateway is None
    resolved_config = config or (gateway.config if gateway is not None else GatewayConfig.from_env())

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        active_gateway = gateway or GeminiGateway(config=resolved_config)
        app.state.gateway = active_gateway
        try:
            yield
        finally:
            if owns_gateway:
                active_gateway.close()

    app = FastAPI(
        title="Gemini LLM Gateway",
        version="0.1.0",
        description="Routes between fast and strong Gemini models, caches repeated requests, and logs token cost.",
        lifespan=lifespan,
    )

    @app.exception_handler(ProviderError)
    def _handle_provider_error(_request: Request, exc: ProviderError) -> JSONResponse:
        return JSONResponse(status_code=502, content={"detail": str(exc)})

    def _get_gateway(request: Request) -> GeminiGateway:
        return request.app.state.gateway

    @app.get("/health")
    def health(request: Request) -> dict[str, Any]:
        gw = _get_gateway(request)
        return {
            "status": "ok",
            "fast_model": gw.config.fast_model,
            "strong_model": gw.config.strong_model,
            "routing_strategy": gw.config.routing_strategy,
            "cache_enabled": gw.config.cache_enabled,
            "mock_mode": gw.config.mock_mode,
        }

    @app.post("/v1/generate", response_model=GatewayResponse)
    def generate(
        payload: GatewayRequest,
        request: Request,
        response: Response,
        cache_control: str | None = Header(default=None),
    ) -> GatewayResponse:
        gw = _get_gateway(request)
        effective_payload = (
            payload.model_copy(update={"use_cache": False})
            if _cache_control_disables_cache(cache_control)
            else payload
        )
        result = gw.generate(effective_payload)
        _apply_gateway_headers(response, result)
        return result

    @app.post("/v1/chat/completions")
    def chat_completions(
        payload: ChatCompletionsRequest,
        request: Request,
        response: Response,
        cache_control: str | None = Header(default=None),
    ) -> dict[str, Any]:
        gw = _get_gateway(request)
        use_cache = payload.use_cache and not _cache_control_disables_cache(cache_control)
        gw_req = GatewayRequest(
            messages=payload.messages,
            model=payload.model,
            temperature=payload.temperature,
            max_output_tokens=payload.max_tokens,
            top_p=payload.top_p,
            use_cache=use_cache,
            metadata=payload.metadata,
        )
        result = gw.generate(gw_req)
        _apply_gateway_headers(response, result)

        return {
            "id": result.request_id,
            "object": "chat.completion",
            "created": int(time.time()),
            "model": result.model,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": result.text},
                    "finish_reason": (result.finish_reason or "stop").lower(),
                }
            ],
            "usage": {
                "prompt_tokens": result.usage.prompt_tokens,
                "completion_tokens": result.usage.output_tokens + result.usage.thinking_tokens,
                "total_tokens": result.usage.total_tokens,
                "cached_input_tokens": result.usage.cached_input_tokens,
                "thinking_tokens": result.usage.thinking_tokens,
            },
            "gateway": {
                "tier": result.route.tier,
                "route_reason": result.route.reason,
                "route_score": result.route.score,
                "cache_hit": result.cache_hit,
                "cost_usd": result.cost_usd,
                "saved_cost_usd": result.saved_cost_usd,
                "routing_savings_usd": result.routing_savings_usd,
                "latency_ms": result.latency_ms,
            },
        }

    @app.get("/v1/stats")
    def stats(
        request: Request,
        since: str | None = Query(default=None),
        model: str | None = Query(default=None),
    ) -> dict[str, Any]:
        gw = _get_gateway(request)
        summary = gw.stats(since_iso=since, model=model).model_dump()
        summary["cache"] = gw.cache_stats()
        return summary

    @app.get("/v1/logs")
    def logs(
        request: Request,
        limit: int = Query(default=50, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
        model: str | None = Query(default=None),
        cache_hit: bool | None = Query(default=None),
    ) -> dict[str, Any]:
        gw = _get_gateway(request)
        items = gw.logs(limit=limit, offset=offset, model=model, cache_hit=cache_hit)
        return {"count": len(items), "items": items}

    @app.delete("/v1/cache")
    def clear_cache(
        request: Request,
        expired_only: bool = Query(default=False),
    ) -> dict[str, int]:
        gw = _get_gateway(request)
        removed = gw.clear_cache(expired_only=expired_only)
        return {"removed": removed}

    return app
