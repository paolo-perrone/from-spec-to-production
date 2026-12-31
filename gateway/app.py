"""The HTTP service (SPEC.md, sections 1-4)."""
import json
import logging
import math
import re
import sys
import time
import uuid
from typing import Literal
from threading import Lock

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from gateway.backends import BackendError, BlockedError
from gateway.cache import Cache
from gateway.routing import choose_model, other_model

_REQUEST_ID_RE = re.compile(r"[A-Za-z0-9._-]{1,64}")

logger = logging.getLogger("gateway")
if not logger.handlers:
    _handler = logging.StreamHandler(sys.stdout)
    _handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(_handler)
    logger.setLevel(logging.INFO)


class GenerateRequest(BaseModel):
    """Request payload for POST /v1/generate."""

    prompt: str = Field(..., min_length=1, max_length=32_000)
    max_tokens: int = Field(default=256, ge=1, le=4_096)
    quality: Literal["auto", "fast", "best"] = "auto"
    stream: bool = False


def _resolve_request_id(header_value: str | None) -> str:
    if header_value and _REQUEST_ID_RE.fullmatch(header_value):
        return header_value
    return uuid.uuid4().hex


def _nearest_rank_percentile(sorted_values: list[float], percentile: int) -> float:
    if not sorted_values:
        return 0.0
    rank = math.ceil((percentile / 100.0) * len(sorted_values))
    return sorted_values[max(0, rank - 1)]


def _compute_cost_usd(model: str, input_tokens: int, output_tokens: int, config) -> float:
    price = config.prices[model]
    return input_tokens * (price.input_per_m / 1_000_000.0) + output_tokens * (
        price.output_per_m / 1_000_000.0
    )


def _log_request(
    *,
    request_id: str,
    model: str,
    cached: bool,
    fallback: bool,
    truncated: bool,
    status: int,
    latency_ms: float,
    cost_usd: float | None,
    severity: str,
    errors: list[dict[str, object]],
    model_version: str | None,
    stream: bool = False,
    first_token_ms: float | None = None,
    interrupted: bool = False,
) -> None:
    payload = json.dumps(
        {
            "request_id": request_id,
            "model": model,
            "cached": cached,
            "fallback": fallback,
            "truncated": truncated,
            "status": status,
            "latency_ms": latency_ms,
            "cost_usd": cost_usd,
            "severity": severity,
            "errors": errors,
            "stream": stream,
            "first_token_ms": first_token_ms,
            "interrupted": interrupted,
            "model_version": model_version,
        }
    )
    level = {
        "INFO": logging.INFO,
        "WARNING": logging.WARNING,
        "ERROR": logging.ERROR,
    }.get(severity, logging.INFO)
    logger.log(level, payload)


def _sse_event(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _json_response(status_code: int, content: dict, request_id: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=content,
        headers={"X-Request-ID": request_id},
    )


def create_app(backend, config, clock=time.monotonic, sleep=time.sleep) -> FastAPI:
    """Create and configure the FastAPI LLM gateway application."""
    app = FastAPI(title="llm-gateway")
    cache = Cache(config.cache_ttl_seconds, clock)

    metrics = {
        "requests": 0,
        "cache_hits": 0,
        "cost_usd_total": 0.0,
        "cost_unknown_calls": 0,
        "latencies_ms": [],
        "by_model": {
            config.fast_model: {"requests": 0, "cost_usd": 0.0},
            config.strong_model: {"requests": 0, "cost_usd": 0.0},
        },
    }

    metrics_lock = Lock()

    def _record_metrics(
        *,
        latency_ms: float,
        model: str | None = None,
        cost_usd: float = 0.0,
        cache_hit: bool = False,
        cost_unknown: bool = False,
    ) -> None:
        with metrics_lock:  # requests run in several threads at once
            metrics["requests"] += 1
            metrics["latencies_ms"].append(latency_ms)
            if cache_hit:
                metrics["cache_hits"] += 1
            if cost_unknown:
                metrics["cost_unknown_calls"] += 1
            if model is not None:
                bucket = metrics["by_model"].setdefault(model, {"requests": 0, "cost_usd": 0.0})
                bucket["requests"] += 1
                bucket["cost_usd"] += cost_usd
                metrics["cost_usd_total"] += cost_usd

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/metrics")
    def get_metrics() -> dict:
        total = metrics["requests"]
        sorted_latencies = sorted(metrics["latencies_ms"])
        return {
            "requests": total,
            "cache_hits": metrics["cache_hits"],
            "cache_hit_rate": (metrics["cache_hits"] / total) if total else 0.0,
            "p50_ms": _nearest_rank_percentile(sorted_latencies, 50),
            "p99_ms": _nearest_rank_percentile(sorted_latencies, 99),
            "cost_usd_total": metrics["cost_usd_total"],
            "cost_unknown_calls": metrics["cost_unknown_calls"],
            "by_model": {
                name: dict(stats) for name, stats in metrics["by_model"].items()
            },
        }

    @app.post("/v1/generate")
    def generate(body: GenerateRequest, request: Request):
        start = clock()
        request_id = _resolve_request_id(request.headers.get("X-Request-ID"))
        model = choose_model(body.quality, body.prompt, config)
        cache_key = (body.prompt, body.max_tokens, model)

        cached_text = cache.get(cache_key)
        if cached_text is not None:
            latency_ms = (clock() - start) * 1000.0
            first_token_ms = latency_ms if body.stream else None
            _record_metrics(latency_ms=latency_ms, model=model, cost_usd=0.0, cache_hit=True)
            _log_request(
                request_id=request_id,
                model=model,
                cached=True,
                fallback=False,
                truncated=False,
                status=200,
                latency_ms=latency_ms,
                cost_usd=0.0,
                severity="INFO",
                errors=[],
                model_version=None,
                stream=body.stream,
                first_token_ms=first_token_ms,
                interrupted=False,
            )
            if body.stream:
                return StreamingResponse(
                    iter(
                        [
                            _sse_event("delta", {"text": cached_text}),
                            _sse_event(
                                "done",
                                {
                                    "model": model,
                                    "cached": True,
                                    "fallback": False,
                                    "truncated": False,
                                    "latency_ms": latency_ms,
                                    "first_token_ms": first_token_ms,
                                    "cost_usd": 0.0,
                                    "request_id": request_id,
                                },
                            ),
                        ]
                    ),
                    media_type="text/event-stream",
                    headers={"X-Request-ID": request_id},
                )
            return _json_response(
                200,
                {
                    "text": cached_text,
                    "model": model,
                    "cached": True,
                    "fallback": False,
                    "truncated": False,
                    "latency_ms": latency_ms,
                    "cost_usd": 0.0,
                    "request_id": request_id,
                },
                request_id,
            )

        errors: list[dict[str, object]] = []
        fallback = False
        candidates = [model, other_model(model, config)]
        result = None
        answering_model = model

        def _attempt(candidate: str, *, is_fallback: bool):
            call_start = clock()
            try:
                if body.stream:
                    stream_iter = iter(backend.generate_stream(candidate, body.prompt, body.max_tokens))
                    first_piece = None
                    completion_result = None
                    for item in stream_iter:
                        if isinstance(item, str):
                            first_piece = item
                            break
                        completion_result = item
                    return (first_piece, stream_iter, completion_result, call_start), None
                return backend.generate(candidate, body.prompt, body.max_tokens), None
            except BlockedError as exc:
                # Safety blocks are final: never retry on the fallback model and never cache.
                latency_ms = (clock() - start) * 1000.0
                _record_metrics(latency_ms=latency_ms)
                _log_request(
                    request_id=request_id,
                    model=candidate,
                    cached=False,
                    fallback=is_fallback,
                    truncated=False,
                    status=400,
                    latency_ms=latency_ms,
                    cost_usd=0.0,
                    severity="WARNING",
                    errors=errors,
                    model_version=None,
                    stream=body.stream,
                    first_token_ms=None,
                    interrupted=False,
                )
                return None, _json_response(
                    400,
                    {
                        "error": "blocked",
                        "reason": str(exc),
                        "request_id": request_id,
                    },
                    request_id,
                )
            except BackendError as exc:
                errors.append(
                    {
                        "model": candidate,
                        "reason": str(exc),
                        "ms": round((clock() - call_start) * 1000),
                    }
                )
                return None, None

        for idx, candidate in enumerate(candidates):
            answering_model = candidate
            fallback = idx > 0
            result, blocked_response = _attempt(candidate, is_fallback=fallback)
            if blocked_response is not None:
                return blocked_response
            if result is not None:
                break

        if (
            result is None
            and len(errors) == 2
            and all(e["reason"] == "ClientError 429" for e in errors)
            and (clock() - start) < config.retry_within_s
        ):
            sleep(config.retry_wait_s)
            answering_model = model
            fallback = False
            result, blocked_response = _attempt(model, is_fallback=False)
            if blocked_response is not None:
                return blocked_response

        if result is None:
            latency_ms = (clock() - start) * 1000.0
            _record_metrics(latency_ms=latency_ms)
            _log_request(
                request_id=request_id,
                model=answering_model,
                cached=False,
                fallback=fallback,
                truncated=False,
                status=502,
                latency_ms=latency_ms,
                cost_usd=0.0,
                severity="ERROR",
                errors=errors,
                model_version=None,
                stream=body.stream,
                first_token_ms=None,
                interrupted=False,
            )
            return _json_response(
                502,
                {"error": "upstream_unavailable", "request_id": request_id},
                request_id,
            )

        def _finish_success(completion, *, is_stream: bool, first_token_ms: float | None):
            truncated = completion.finish_reason == "MAX_TOKENS"
            if not truncated:
                cache.put(cache_key, completion.text)

            cost_usd = _compute_cost_usd(
                answering_model,
                completion.input_tokens,
                completion.output_tokens,
                config,
            )
            latency_ms = (clock() - start) * 1000.0
            severity = "WARNING" if errors else "INFO"

            _record_metrics(latency_ms=latency_ms, model=answering_model, cost_usd=cost_usd)
            _log_request(
                request_id=request_id,
                model=answering_model,
                cached=False,
                fallback=fallback,
                truncated=truncated,
                status=200,
                latency_ms=latency_ms,
                cost_usd=cost_usd,
                severity=severity,
                errors=errors,
                model_version=completion.model_version,
                stream=is_stream,
                first_token_ms=first_token_ms,
                interrupted=False,
            )
            return truncated, latency_ms, cost_usd

        if not body.stream:
            truncated, latency_ms, cost_usd = _finish_success(
                result, is_stream=False, first_token_ms=None
            )
            return _json_response(
                200,
                {
                    "text": result.text,
                    "model": answering_model,
                    "cached": False,
                    "fallback": fallback,
                    "truncated": truncated,
                    "latency_ms": latency_ms,
                    "cost_usd": cost_usd,
                    "request_id": request_id,
                },
                request_id,
            )

        first_piece, stream_iter, completion_result, call_start = result
        first_token_ms = (clock() - start) * 1000.0

        def iter_events():
            nonlocal completion_result
            if first_piece is not None:
                yield _sse_event("delta", {"text": first_piece})
            if completion_result is None:
                try:
                    for item in stream_iter:
                        if isinstance(item, str):
                            yield _sse_event("delta", {"text": item})
                        else:
                            completion_result = item
                            break
                except BackendError as exc:
                    errors.append(
                        {
                            "model": answering_model,
                            "reason": str(exc),
                            "ms": round((clock() - call_start) * 1000),
                        }
                    )
                    latency_ms = (clock() - start) * 1000.0
                    _record_metrics(latency_ms=latency_ms, cost_unknown=True)
                    _log_request(
                        request_id=request_id,
                        model=answering_model,
                        cached=False,
                        fallback=fallback,
                        truncated=False,
                        status=200,
                        latency_ms=latency_ms,
                        cost_usd=None,
                        severity="ERROR",
                        errors=errors,
                        model_version=None,
                        stream=True,
                        first_token_ms=first_token_ms,
                        interrupted=True,
                    )
                    yield _sse_event(
                        "error",
                        {"error": "upstream_interrupted", "request_id": request_id},
                    )
                    return
                except BlockedError as exc:
                    latency_ms = (clock() - start) * 1000.0
                    _record_metrics(latency_ms=latency_ms, cost_unknown=True)
                    _log_request(
                        request_id=request_id,
                        model=answering_model,
                        cached=False,
                        fallback=fallback,
                        truncated=False,
                        status=200,
                        latency_ms=latency_ms,
                        cost_usd=None,
                        severity="WARNING",
                        errors=errors,
                        model_version=None,
                        stream=True,
                        first_token_ms=first_token_ms,
                        interrupted=True,
                    )
                    yield _sse_event(
                        "error",
                        {
                            "error": "blocked",
                            "reason": str(exc),
                            "request_id": request_id,
                        },
                    )
                    return

            truncated, latency_ms, cost_usd = _finish_success(
                completion_result, is_stream=True, first_token_ms=first_token_ms
            )
            yield _sse_event(
                "done",
                {
                    "model": answering_model,
                    "cached": False,
                    "fallback": fallback,
                    "truncated": truncated,
                    "latency_ms": latency_ms,
                    "first_token_ms": first_token_ms,
                    "cost_usd": cost_usd,
                    "request_id": request_id,
                },
            )

        return StreamingResponse(
            iter_events(),
            media_type="text/event-stream",
            headers={"X-Request-ID": request_id},
        )

    return app
