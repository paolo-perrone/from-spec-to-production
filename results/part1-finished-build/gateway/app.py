"""The HTTP service (SPEC.md, sections 1-4)."""
import json
import logging
import math
import re
import sys
import threading
import time
import uuid
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from gateway.backends import BackendError, BlockedError
from gateway.cache import Cache
from gateway.routing import choose_model, other_model

_REQUEST_ID_RE = re.compile(r"[A-Za-z0-9._-]{1,64}", re.ASCII)
_SEVERITY_LEVELS = {
    "INFO": logging.INFO,
    "WARNING": logging.WARNING,
    "ERROR": logging.ERROR,
}


class GenerateRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=32000)
    max_tokens: int = Field(default=256, ge=1, le=4096)
    quality: Literal["auto", "fast", "best"] = "auto"


def _configure_logger() -> logging.Logger:
    logger = logging.getLogger("gateway")
    logger.setLevel(logging.INFO)
    if not any(getattr(h, "_gateway_stdout", False) for h in logger.handlers):
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter("%(message)s"))
        handler._gateway_stdout = True  # type: ignore[attr-defined]
        logger.addHandler(handler)
    return logger


def _resolve_request_id(header_value: str | None) -> str:
    if header_value and _REQUEST_ID_RE.fullmatch(header_value):
        return header_value
    return uuid.uuid4().hex


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return float(ordered[index])


def create_app(backend, config, clock=time.monotonic) -> FastAPI:
    app = FastAPI(title="llm-gateway")
    cache = Cache(ttl_seconds=config.cache_ttl_seconds, clock=clock)
    logger = _configure_logger()
    metrics_lock = threading.Lock()
    state = {
        "requests": 0,
        "cache_hits": 0,
        "latencies_ms": [],
        "cost_usd_total": 0.0,
        "by_model": {},
    }

    def record(latency_ms: float, model: str | None, cached: bool, cost_usd: float) -> None:
        with metrics_lock:
            state["requests"] += 1
            if cached:
                state["cache_hits"] += 1
            state["latencies_ms"].append(latency_ms)
            state["cost_usd_total"] += cost_usd
            if model is not None:
                entry = state["by_model"].setdefault(model, {"requests": 0, "cost_usd": 0.0})
                entry["requests"] += 1
                entry["cost_usd"] += cost_usd

    def emit_log(
        *,
        request_id: str,
        model: str | None,
        cached: bool,
        fallback: bool,
        truncated: bool,
        status: int,
        latency_ms: float,
        cost_usd: float,
        severity: str,
        errors: list[dict[str, str]],
        model_version: str | None,
    ) -> None:
        payload = {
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
            "model_version": model_version,
        }
        logger.log(_SEVERITY_LEVELS[severity], json.dumps(payload))

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    @app.get("/metrics")
    def metrics():
        with metrics_lock:
            requests_count = state["requests"]
            cache_hits = state["cache_hits"]
            latencies = list(state["latencies_ms"])
            cost_usd_total = state["cost_usd_total"]
            by_model = {m: dict(stats) for m, stats in state["by_model"].items()}
        return {
            "requests": requests_count,
            "cache_hits": cache_hits,
            "cache_hit_rate": cache_hits / requests_count if requests_count else 0.0,
            "p50_ms": _percentile(latencies, 50),
            "p99_ms": _percentile(latencies, 99),
            "cost_usd_total": cost_usd_total,
            "by_model": by_model,
        }

    @app.post("/v1/generate")
    def generate(req: GenerateRequest, request: Request):
        start = clock()
        request_id = _resolve_request_id(request.headers.get("X-Request-ID"))
        headers = {"X-Request-ID": request_id}
        routed_model = choose_model(req.quality, req.prompt, config)
        cache_key = (req.prompt, req.max_tokens, routed_model)

        cached_text = cache.get(cache_key)
        if cached_text is not None:
            latency_ms = (clock() - start) * 1000.0
            record(latency_ms, routed_model, cached=True, cost_usd=0.0)
            emit_log(
                request_id=request_id,
                model=routed_model,
                cached=True,
                fallback=False,
                truncated=False,
                status=200,
                latency_ms=latency_ms,
                cost_usd=0.0,
                severity="INFO",
                errors=[],
                model_version=None,
            )
            return JSONResponse(
                status_code=200,
                content={
                    "text": cached_text,
                    "model": routed_model,
                    "cached": True,
                    "fallback": False,
                    "truncated": False,
                    "latency_ms": latency_ms,
                    "cost_usd": 0.0,
                    "request_id": request_id,
                },
                headers=headers,
            )

        errors: list[dict[str, str]] = []
        fallback = False
        answered_model = routed_model
        completion = None

        try:
            completion = backend.generate(routed_model, req.prompt, req.max_tokens)
        except BlockedError as exc:
            latency_ms = (clock() - start) * 1000.0
            record(latency_ms, None, cached=False, cost_usd=0.0)
            emit_log(
                request_id=request_id,
                model=routed_model,
                cached=False,
                fallback=False,
                truncated=False,
                status=400,
                latency_ms=latency_ms,
                cost_usd=0.0,
                severity="WARNING",
                errors=errors,
                model_version=None,
            )
            return JSONResponse(
                status_code=400,
                content={"error": "blocked", "reason": str(exc), "request_id": request_id},
                headers=headers,
            )
        except BackendError as exc:
            errors.append({"model": routed_model, "reason": str(exc)})
            fallback = True
            answered_model = other_model(routed_model, config)
            try:
                completion = backend.generate(answered_model, req.prompt, req.max_tokens)
            except BlockedError as exc2:
                latency_ms = (clock() - start) * 1000.0
                record(latency_ms, None, cached=False, cost_usd=0.0)
                emit_log(
                    request_id=request_id,
                    model=answered_model,
                    cached=False,
                    fallback=True,
                    truncated=False,
                    status=400,
                    latency_ms=latency_ms,
                    cost_usd=0.0,
                    severity="WARNING",
                    errors=errors,
                    model_version=None,
                )
                return JSONResponse(
                    status_code=400,
                    content={"error": "blocked", "reason": str(exc2), "request_id": request_id},
                    headers=headers,
                )
            except BackendError as exc2:
                errors.append({"model": answered_model, "reason": str(exc2)})
                latency_ms = (clock() - start) * 1000.0
                record(latency_ms, None, cached=False, cost_usd=0.0)
                emit_log(
                    request_id=request_id,
                    model=None,
                    cached=False,
                    fallback=True,
                    truncated=False,
                    status=502,
                    latency_ms=latency_ms,
                    cost_usd=0.0,
                    severity="ERROR",
                    errors=errors,
                    model_version=None,
                )
                return JSONResponse(
                    status_code=502,
                    content={"error": "upstream_unavailable", "request_id": request_id},
                    headers=headers,
                )

        truncated = completion.finish_reason == "MAX_TOKENS"
        if not truncated:
            cache.put(cache_key, completion.text)

        price = config.prices[answered_model]
        cost_usd = (
            completion.input_tokens * price.input_per_m
            + completion.output_tokens * price.output_per_m
        ) / 1_000_000
        latency_ms = (clock() - start) * 1000.0
        severity = "WARNING" if fallback else "INFO"

        record(latency_ms, answered_model, cached=False, cost_usd=cost_usd)
        emit_log(
            request_id=request_id,
            model=answered_model,
            cached=False,
            fallback=fallback,
            truncated=truncated,
            status=200,
            latency_ms=latency_ms,
            cost_usd=cost_usd,
            severity=severity,
            errors=errors,
            model_version=completion.model_version,
        )
        return JSONResponse(
            status_code=200,
            content={
                "text": completion.text,
                "model": answered_model,
                "cached": False,
                "fallback": fallback,
                "truncated": truncated,
                "latency_ms": latency_ms,
                "cost_usd": cost_usd,
                "request_id": request_id,
            },
            headers=headers,
        )

    return app
