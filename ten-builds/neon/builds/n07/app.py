from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import threading
import time
from typing import Any, TypeVar

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse, StreamingResponse
from google import genai
from pydantic import BaseModel

T = TypeVar("T")

DEFAULT_CACHE_SECONDS = 3600.0
DEFAULT_HEDGE_DELAY_SECONDS = 2.0


@dataclass(frozen=True)
class ModelSpec:
    name: str
    price_in_per_million: float
    price_out_per_million: float

    def calculate_cost(self, input_tokens: int, output_tokens: int) -> float:
        return (
            input_tokens * self.price_in_per_million
            + output_tokens * self.price_out_per_million
        ) / 1_000_000.0


@dataclass(frozen=True)
class Settings:
    first_model: ModelSpec
    second_model: ModelSpec
    cache_seconds: float = DEFAULT_CACHE_SECONDS
    log_file: str = ""
    hedge_delay_seconds: float = DEFAULT_HEDGE_DELAY_SECONDS

    @classmethod
    def from_env(cls) -> Settings:
        def _env_float(key: str, default: float = 0.0) -> float:
            raw = os.environ.get(key)
            if raw is None or raw.strip() == "":
                return default
            return float(raw)

        return cls(
            first_model=ModelSpec(
                name=os.environ.get("FIRST_MODEL", ""),
                price_in_per_million=_env_float("FIRST_PRICE_IN", 0.0),
                price_out_per_million=_env_float("FIRST_PRICE_OUT", 0.0),
            ),
            second_model=ModelSpec(
                name=os.environ.get("SECOND_MODEL", ""),
                price_in_per_million=_env_float("SECOND_PRICE_IN", 0.0),
                price_out_per_million=_env_float("SECOND_PRICE_OUT", 0.0),
            ),
            cache_seconds=_env_float("CACHE_SECONDS", DEFAULT_CACHE_SECONDS),
            log_file=os.environ.get("LOG_FILE", ""),
            hedge_delay_seconds=_env_float(
                "HEDGE_DELAY_SECONDS", DEFAULT_HEDGE_DELAY_SECONDS
            ),
        )


class AnswerCache:
    def __init__(
        self,
        ttl_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl_seconds = ttl_seconds
        self._clock = clock
        self._entries: dict[str, tuple[str, float]] = {}
        self._lock = threading.Lock()

    def get(self, question: str) -> str | None:
        if self._ttl_seconds <= 0:
            return None
        now = self._clock()
        with self._lock:
            entry = self._entries.get(question)
            if entry is None:
                return None
            answer, expires_at = entry
            if now >= expires_at:
                del self._entries[question]
                return None
            return answer

    def set(self, question: str, answer: str) -> None:
        if self._ttl_seconds <= 0:
            return
        expires_at = self._clock() + self._ttl_seconds
        with self._lock:
            self._entries[question] = (answer, expires_at)


class CostTracker:
    def __init__(self, log_file: str) -> None:
        self._log_file = log_file
        self._total_cost_usd = 0.0
        self._lock = threading.Lock()

    @property
    def total_cost_usd(self) -> float:
        with self._lock:
            return self._total_cost_usd

    def record(
        self,
        *,
        cost_usd: float,
        model: str | None,
        cached: bool,
        stream: bool,
        input_tokens: int,
        output_tokens: int,
        latency_ms: float,
        error: str | None = None,
    ) -> None:
        entry: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "model": model,
            "cached": cached,
            "stream": stream,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cost_usd": cost_usd,
            "latency_ms": round(latency_ms, 2),
        }
        if error is not None:
            entry["error"] = error

        line = json.dumps(entry) + "\n"
        with self._lock:
            self._total_cost_usd += cost_usd
            if self._log_file:
                path = Path(self._log_file)
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("a", encoding="utf-8") as fh:
                    fh.write(line)
                    fh.flush()


def extract_token_counts(usage_metadata: Any) -> tuple[int, int]:
    if usage_metadata is None:
        return 0, 0
    input_tokens = getattr(usage_metadata, "prompt_token_count", None) or 0
    candidates_tokens = getattr(usage_metadata, "candidates_token_count", None) or 0
    thoughts_tokens = getattr(usage_metadata, "thoughts_token_count", None) or 0
    return int(input_tokens), int(candidates_tokens + thoughts_tokens)


def _consume_task_exception(task: asyncio.Task[Any]) -> None:
    if not task.cancelled():
        try:
            task.exception()
        except Exception:
            pass


def _cancel_task(task: asyncio.Task[Any]) -> None:
    if not task.done():
        task.cancel()
        task.add_done_callback(_consume_task_exception)
    else:
        _consume_task_exception(task)


async def _close_stream(stream: Any) -> None:
    aclose = getattr(stream, "aclose", None)
    if aclose is not None:
        try:
            await aclose()
        except Exception:
            pass


@dataclass
class StreamStart:
    first_chunk: Any
    stream: AsyncIterator[Any]


class GeminiService:
    def __init__(
        self,
        settings: Settings,
        client: Any | None = None,
    ) -> None:
        self.settings = settings
        self._client = client
        self._owns_client = client is None
        self._client_lock = threading.Lock()

    def _get_client(self) -> Any:
        if self._client is None:
            with self._client_lock:
                if self._client is None:
                    self._client = genai.Client()
        return self._client

    async def aclose(self) -> None:
        if self._client is not None and self._owns_client:
            aio = getattr(self._client, "aio", None)
            if aio is not None and hasattr(aio, "aclose"):
                await aio.aclose()
            elif hasattr(self._client, "close"):
                self._client.close()

    async def _hedged_call(
        self,
        call_fn: Callable[[ModelSpec], Awaitable[T]],
        on_discard: Callable[[T], Awaitable[None]] | None = None,
    ) -> tuple[ModelSpec, T]:
        first_spec = self.settings.first_model
        second_spec = self.settings.second_model

        t1 = asyncio.create_task(call_fn(first_spec))
        if not second_spec.name:
            try:
                res = await t1
                return first_spec, res
            except BaseException:
                _cancel_task(t1)
                raise

        try:
            done, _ = await asyncio.wait(
                {t1}, timeout=self.settings.hedge_delay_seconds
            )
            if t1 in done:
                exc = t1.exception()
                if exc is None:
                    return first_spec, t1.result()
                res2 = await call_fn(second_spec)
                return second_spec, res2

            t2 = asyncio.create_task(call_fn(second_spec))
        except BaseException:
            _cancel_task(t1)
            raise

        tasks: dict[asyncio.Task[T], ModelSpec] = {t1: first_spec, t2: second_spec}
        pending: set[asyncio.Task[T]] = {t1, t2}
        last_exc: BaseException | None = None

        try:
            while pending:
                done, pending = await asyncio.wait(
                    pending, return_when=asyncio.FIRST_COMPLETED
                )
                winner: tuple[ModelSpec, T] | None = None
                for task in done:
                    exc = task.exception()
                    if exc is None:
                        if winner is None:
                            winner = (tasks[task], task.result())
                        elif on_discard is not None:
                            await on_discard(task.result())
                    else:
                        last_exc = exc

                if winner is not None:
                    for loser in pending:
                        _cancel_task(loser)
                    return winner
        except BaseException:
            for task in pending:
                _cancel_task(task)
            raise

        assert last_exc is not None
        raise last_exc

    async def generate(self, question: str) -> tuple[ModelSpec, Any]:
        client = self._get_client()

        async def _call(spec: ModelSpec) -> Any:
            return await client.aio.models.generate_content(
                model=spec.name,
                contents=question,
            )

        return await self._hedged_call(_call)

    async def generate_stream(self, question: str) -> tuple[ModelSpec, StreamStart]:
        client = self._get_client()

        async def _start(spec: ModelSpec) -> StreamStart:
            stream = await client.aio.models.generate_content_stream(
                model=spec.name,
                contents=question,
            )
            try:
                first_chunk = await anext(stream)
            except StopAsyncIteration:
                first_chunk = None
            except BaseException:
                await _close_stream(stream)
                raise
            return StreamStart(first_chunk=first_chunk, stream=stream)

        async def _discard(started: StreamStart) -> None:
            await _close_stream(started.stream)

        return await self._hedged_call(_start, on_discard=_discard)


class AskRequest(BaseModel):
    question: str
    stream: bool = False


def create_app(
    settings: Settings | None = None,
    client: Any | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> FastAPI:
    cfg = settings if settings is not None else Settings.from_env()
    cache = AnswerCache(ttl_seconds=cfg.cache_seconds, clock=clock)
    tracker = CostTracker(log_file=cfg.log_file)
    service = GeminiService(settings=cfg, client=client)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        await service.aclose()

    app = FastAPI(lifespan=lifespan)

    @app.post("/ask")
    async def ask(req: AskRequest) -> Any:
        started_at = time.monotonic()
        cached_answer = cache.get(req.question)

        if cached_answer is not None:
            latency_ms = (time.monotonic() - started_at) * 1000.0
            tracker.record(
                cost_usd=0.0,
                model=None,
                cached=True,
                stream=req.stream,
                input_tokens=0,
                output_tokens=0,
                latency_ms=latency_ms,
            )
            if req.stream:

                async def _cached_stream() -> AsyncIterator[str]:
                    if cached_answer:
                        yield f"data: {json.dumps({'text': cached_answer})}\n\n"
                    yield "data: [DONE]\n\n"

                return StreamingResponse(
                    _cached_stream(),
                    media_type="text/event-stream",
                    headers={
                        "Cache-Control": "no-cache",
                        "X-Accel-Buffering": "no",
                    },
                )
            return JSONResponse({"answer": cached_answer})

        if req.stream:
            try:
                spec, started = await service.generate_stream(req.question)
            except Exception as exc:
                latency_ms = (time.monotonic() - started_at) * 1000.0
                tracker.record(
                    cost_usd=0.0,
                    model=None,
                    cached=False,
                    stream=True,
                    input_tokens=0,
                    output_tokens=0,
                    latency_ms=latency_ms,
                    error=str(exc),
                )
                raise HTTPException(
                    status_code=502, detail=f"Model call failed: {exc}"
                ) from exc

            async def _event_stream() -> AsyncIterator[str]:
                parts: list[str] = []
                last_usage: Any = None
                try:
                    if started.first_chunk is not None:
                        if getattr(started.first_chunk, "usage_metadata", None) is not None:
                            last_usage = started.first_chunk.usage_metadata
                        text = getattr(started.first_chunk, "text", None)
                        if text:
                            parts.append(text)
                            yield f"data: {json.dumps({'text': text})}\n\n"

                    async for chunk in started.stream:
                        if getattr(chunk, "usage_metadata", None) is not None:
                            last_usage = chunk.usage_metadata
                        text = getattr(chunk, "text", None)
                        if text:
                            parts.append(text)
                            yield f"data: {json.dumps({'text': text})}\n\n"

                    full_answer = "".join(parts)
                    cache.set(req.question, full_answer)
                    in_tok, out_tok = extract_token_counts(last_usage)
                    cost_usd = spec.calculate_cost(in_tok, out_tok)
                    latency_ms = (time.monotonic() - started_at) * 1000.0
                    tracker.record(
                        cost_usd=cost_usd,
                        model=spec.name,
                        cached=False,
                        stream=True,
                        input_tokens=in_tok,
                        output_tokens=out_tok,
                        latency_ms=latency_ms,
                    )
                    yield "data: [DONE]\n\n"
                except Exception as exc:
                    in_tok, out_tok = extract_token_counts(last_usage)
                    cost_usd = spec.calculate_cost(in_tok, out_tok)
                    latency_ms = (time.monotonic() - started_at) * 1000.0
                    tracker.record(
                        cost_usd=cost_usd,
                        model=spec.name,
                        cached=False,
                        stream=True,
                        input_tokens=in_tok,
                        output_tokens=out_tok,
                        latency_ms=latency_ms,
                        error=str(exc),
                    )
                    raise
                finally:
                    await _close_stream(started.stream)

            return StreamingResponse(
                _event_stream(),
                media_type="text/event-stream",
                headers={
                    "Cache-Control": "no-cache",
                    "X-Accel-Buffering": "no",
                },
            )

        try:
            spec, response = await service.generate(req.question)
        except Exception as exc:
            latency_ms = (time.monotonic() - started_at) * 1000.0
            tracker.record(
                cost_usd=0.0,
                model=None,
                cached=False,
                stream=False,
                input_tokens=0,
                output_tokens=0,
                latency_ms=latency_ms,
                error=str(exc),
            )
            raise HTTPException(
                status_code=502, detail=f"Model call failed: {exc}"
            ) from exc

        answer = getattr(response, "text", None) or ""
        cache.set(req.question, answer)
        in_tok, out_tok = extract_token_counts(
            getattr(response, "usage_metadata", None)
        )
        cost_usd = spec.calculate_cost(in_tok, out_tok)
        latency_ms = (time.monotonic() - started_at) * 1000.0
        tracker.record(
            cost_usd=cost_usd,
            model=spec.name,
            cached=False,
            stream=False,
            input_tokens=in_tok,
            output_tokens=out_tok,
            latency_ms=latency_ms,
        )
        return JSONResponse({"answer": answer})

    @app.get("/stats")
    async def stats() -> JSONResponse:
        return JSONResponse({"total_cost_usd": tracker.total_cost_usd})

    return app


app = create_app()
