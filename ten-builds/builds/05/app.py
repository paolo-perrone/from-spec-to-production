from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
import time
from typing import Any, AsyncIterator, Callable

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from google import genai
from pydantic import BaseModel


@dataclass
class Settings:
    first_model: str
    second_model: str
    first_price_in: float
    first_price_out: float
    second_price_in: float
    second_price_out: float
    cache_seconds: float
    log_file: str
    hedge_delay_seconds: float = 2.0

    @classmethod
    def from_env(cls) -> "Settings":
        cache_raw = os.environ.get("CACHE_SECONDS", "").strip()
        cache_seconds = float(cache_raw) if cache_raw else 3600.0
        hedge_raw = os.environ.get("HEDGE_DELAY_SECONDS", "").strip()
        hedge_delay = float(hedge_raw) if hedge_raw else 2.0
        return cls(
            first_model=os.environ.get("FIRST_MODEL", "gemini-2.5-flash"),
            second_model=os.environ.get("SECOND_MODEL", "gemini-2.5-pro"),
            first_price_in=float(os.environ.get("FIRST_PRICE_IN", "0") or 0),
            first_price_out=float(os.environ.get("FIRST_PRICE_OUT", "0") or 0),
            second_price_in=float(os.environ.get("SECOND_PRICE_IN", "0") or 0),
            second_price_out=float(os.environ.get("SECOND_PRICE_OUT", "0") or 0),
            cache_seconds=cache_seconds,
            log_file=os.environ.get("LOG_FILE", "requests.jsonl"),
            hedge_delay_seconds=hedge_delay,
        )


class AskRequest(BaseModel):
    question: str
    stream: bool = False


class AskResponse(BaseModel):
    answer: str


class StatsResponse(BaseModel):
    total_cost_usd: float


@dataclass
class CacheEntry:
    answer: str
    expires_at: float


@dataclass
class ModelResult:
    model_key: str
    model_name: str
    answer: str
    input_tokens: int
    output_tokens: int


@dataclass
class StreamStart:
    model_key: str
    model_name: str
    first_chunk: Any
    stream: AsyncIterator[Any]
    latest_usage: Any


def _extract_tokens(usage_metadata: Any) -> tuple[int, int]:
    if usage_metadata is None:
        return 0, 0
    prompt_tokens = getattr(usage_metadata, "prompt_token_count", None) or 0
    candidates_tokens = getattr(usage_metadata, "candidates_token_count", None) or 0
    thoughts_tokens = getattr(usage_metadata, "thoughts_token_count", None) or 0
    return int(prompt_tokens), int(candidates_tokens) + int(thoughts_tokens)


def _compute_cost(
    settings: Settings, model_key: str, input_tokens: int, output_tokens: int
) -> float:
    if model_key == "first":
        price_in = settings.first_price_in
        price_out = settings.first_price_out
    elif model_key == "second":
        price_in = settings.second_price_in
        price_out = settings.second_price_out
    else:
        return 0.0
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000.0


def _consume_background_exception(task: asyncio.Task[Any]) -> None:
    if task.cancelled():
        return
    try:
        task.exception()
    except Exception:
        pass


class AnswerService:
    def __init__(
        self,
        settings: Settings,
        client_factory: Callable[[], Any] | None = None,
    ) -> None:
        self.settings = settings
        self._client_factory = client_factory or (lambda: genai.Client())
        self._client: Any = None
        self._cache: dict[str, CacheEntry] = {}
        self._total_cost_usd: float = 0.0
        self._stats_lock = asyncio.Lock()

    def get_client(self) -> Any:
        if self._client is None:
            self._client = self._client_factory()
        return self._client

    def get_cached(self, question: str) -> str | None:
        entry = self._cache.get(question)
        if entry is None:
            return None
        if time.monotonic() >= entry.expires_at:
            self._cache.pop(question, None)
            return None
        return entry.answer

    def set_cached(self, question: str, answer: str) -> None:
        if self.settings.cache_seconds <= 0:
            return
        self._cache[question] = CacheEntry(
            answer=answer,
            expires_at=time.monotonic() + self.settings.cache_seconds,
        )

    async def record_request(
        self,
        *,
        question: str,
        model: str,
        cached: bool,
        stream: bool,
        input_tokens: int,
        output_tokens: int,
        cost_usd: float,
    ) -> None:
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "question": question,
            "model": model,
            "cached": cached,
            "stream": stream,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cost_usd": cost_usd,
        }
        line = json.dumps(entry) + "\n"
        async with self._stats_lock:
            self._total_cost_usd += cost_usd
            log_path = self.settings.log_file
            parent = os.path.dirname(log_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(line)
                f.flush()

    async def get_total_cost(self) -> float:
        async with self._stats_lock:
            return round(self._total_cost_usd, 12)

    async def _call_generate(
        self, model_key: str, model_name: str, question: str
    ) -> ModelResult:
        client = self.get_client()
        response = await client.aio.models.generate_content(
            model=model_name,
            contents=question,
        )
        text = getattr(response, "text", None) or ""
        usage = getattr(response, "usage_metadata", None)
        in_tok, out_tok = _extract_tokens(usage)
        return ModelResult(
            model_key=model_key,
            model_name=model_name,
            answer=text,
            input_tokens=in_tok,
            output_tokens=out_tok,
        )

    async def _start_stream(
        self, model_key: str, model_name: str, question: str
    ) -> StreamStart:
        client = self.get_client()
        stream = await client.aio.models.generate_content_stream(
            model=model_name,
            contents=question,
        )
        latest_usage = None
        async for chunk in stream:
            chunk_usage = getattr(chunk, "usage_metadata", None)
            if chunk_usage is not None:
                latest_usage = chunk_usage
            chunk_text = getattr(chunk, "text", None)
            if chunk_text:
                return StreamStart(
                    model_key=model_key,
                    model_name=model_name,
                    first_chunk=chunk,
                    stream=stream,
                    latest_usage=latest_usage,
                )
        return StreamStart(
            model_key=model_key,
            model_name=model_name,
            first_chunk=None,
            stream=stream,
            latest_usage=latest_usage,
        )

    async def _race_with_hedge(
        self,
        make_first: Callable[[], Any],
        make_second: Callable[[], Any],
    ) -> Any:
        first_task = asyncio.create_task(make_first())
        done, pending = await asyncio.wait(
            {first_task}, timeout=self.settings.hedge_delay_seconds
        )

        if first_task in done:
            exc = first_task.exception()
            if exc is None:
                return first_task.result()
            errors: list[BaseException] = [exc]
            pending = set()
        else:
            errors = []

        second_task = asyncio.create_task(make_second())
        pending.add(second_task)

        while pending:
            done, pending = await asyncio.wait(
                pending, return_when=asyncio.FIRST_COMPLETED
            )
            for task in done:
                exc = task.exception()
                if exc is None:
                    for remaining in pending:
                        remaining.add_done_callback(_consume_background_exception)
                    return task.result()
                errors.append(exc)

        raise HTTPException(
            status_code=502,
            detail=f"Both models failed: {'; '.join(str(e) for e in errors)}",
        )

    async def ask_non_stream(self, question: str) -> str:
        cached = self.get_cached(question)
        if cached is not None:
            await self.record_request(
                question=question,
                model="cache",
                cached=True,
                stream=False,
                input_tokens=0,
                output_tokens=0,
                cost_usd=0.0,
            )
            return cached

        result: ModelResult = await self._race_with_hedge(
            lambda: self._call_generate("first", self.settings.first_model, question),
            lambda: self._call_generate("second", self.settings.second_model, question),
        )
        cost_usd = _compute_cost(
            self.settings, result.model_key, result.input_tokens, result.output_tokens
        )
        self.set_cached(question, result.answer)
        await self.record_request(
            question=question,
            model=result.model_name,
            cached=False,
            stream=False,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            cost_usd=cost_usd,
        )
        return result.answer

    async def ask_stream(self, question: str) -> AsyncIterator[str]:
        cached = self.get_cached(question)
        if cached is not None:
            async def cached_gen() -> AsyncIterator[str]:
                if cached:
                    yield f"data: {json.dumps({'text': cached})}\n\n"
                await self.record_request(
                    question=question,
                    model="cache",
                    cached=True,
                    stream=True,
                    input_tokens=0,
                    output_tokens=0,
                    cost_usd=0.0,
                )
                yield "data: [DONE]\n\n"

            return cached_gen()

        start: StreamStart = await self._race_with_hedge(
            lambda: self._start_stream("first", self.settings.first_model, question),
            lambda: self._start_stream("second", self.settings.second_model, question),
        )

        async def live_gen() -> AsyncIterator[str]:
            parts: list[str] = []
            latest_usage = start.latest_usage

            if start.first_chunk is not None:
                first_text = getattr(start.first_chunk, "text", None) or ""
                if first_text:
                    parts.append(first_text)
                    yield f"data: {json.dumps({'text': first_text})}\n\n"

                async for chunk in start.stream:
                    chunk_usage = getattr(chunk, "usage_metadata", None)
                    if chunk_usage is not None:
                        latest_usage = chunk_usage
                    chunk_text = getattr(chunk, "text", None) or ""
                    if chunk_text:
                        parts.append(chunk_text)
                        yield f"data: {json.dumps({'text': chunk_text})}\n\n"

            full_answer = "".join(parts)
            in_tok, out_tok = _extract_tokens(latest_usage)
            cost_usd = _compute_cost(
                self.settings, start.model_key, in_tok, out_tok
            )
            self.set_cached(question, full_answer)
            await self.record_request(
                question=question,
                model=start.model_name,
                cached=False,
                stream=True,
                input_tokens=in_tok,
                output_tokens=out_tok,
                cost_usd=cost_usd,
            )
            yield "data: [DONE]\n\n"

        return live_gen()


def create_app(
    settings: Settings | None = None,
    client_factory: Callable[[], Any] | None = None,
) -> FastAPI:
    resolved_settings = settings or Settings.from_env()
    service = AnswerService(resolved_settings, client_factory=client_factory)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.service = service
        yield

    app = FastAPI(lifespan=lifespan)
    app.state.service = service

    @app.post("/ask")
    async def ask(payload: AskRequest) -> Any:
        svc: AnswerService = app.state.service
        if payload.stream:
            stream_iter = await svc.ask_stream(payload.question)
            return StreamingResponse(
                stream_iter,
                media_type="text/event-stream",
                headers={
                    "Cache-Control": "no-cache",
                    "Connection": "keep-alive",
                },
            )
        answer = await svc.ask_non_stream(payload.question)
        return AskResponse(answer=answer)

    @app.get("/stats", response_model=StatsResponse)
    async def stats() -> StatsResponse:
        svc: AnswerService = app.state.service
        total = await svc.get_total_cost()
        return StatsResponse(total_cost_usd=total)

    return app


app = create_app()
