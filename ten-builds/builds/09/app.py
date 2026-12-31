from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
import threading
import time
from typing import Any, AsyncIterator

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from google import genai
from pydantic import BaseModel


@dataclass(frozen=True)
class Settings:
    first_model: str
    second_model: str
    first_price_in: float
    first_price_out: float
    second_price_in: float
    second_price_out: float
    cache_seconds: float
    log_file: str
    hedge_seconds: float = 2.0


def load_settings() -> Settings:
    cache_raw = os.environ.get("CACHE_SECONDS")
    cache_seconds = float(cache_raw) if cache_raw not in (None, "") else 3600.0
    return Settings(
        first_model=os.environ.get("FIRST_MODEL", "gemini-2.5-flash"),
        second_model=os.environ.get("SECOND_MODEL", "gemini-2.5-pro"),
        first_price_in=float(os.environ.get("FIRST_PRICE_IN") or 0.0),
        first_price_out=float(os.environ.get("FIRST_PRICE_OUT") or 0.0),
        second_price_in=float(os.environ.get("SECOND_PRICE_IN") or 0.0),
        second_price_out=float(os.environ.get("SECOND_PRICE_OUT") or 0.0),
        cache_seconds=cache_seconds,
        log_file=os.environ.get("LOG_FILE", "requests.jsonl"),
    )


class AskRequest(BaseModel):
    question: str
    stream: bool = False


class ServiceState:
    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        self.settings = settings
        self._client = client
        self.cache: dict[str, tuple[str, float]] = {}
        self.total_cost_usd: float = 0.0
        self._lock = threading.Lock()

    def get_client(self) -> Any:
        if self._client is None:
            self._client = genai.Client()
        return self._client

    def get_cached(self, question: str) -> str | None:
        if self.settings.cache_seconds <= 0:
            return None
        now = time.monotonic()
        with self._lock:
            entry = self.cache.get(question)
            if entry is None:
                return None
            answer, expires_at = entry
            if now >= expires_at:
                del self.cache[question]
                return None
            return answer

    def set_cached(self, question: str, answer: str) -> None:
        if self.settings.cache_seconds <= 0:
            return
        expires_at = time.monotonic() + self.settings.cache_seconds
        with self._lock:
            self.cache[question] = (answer, expires_at)

    def record_request(
        self,
        *,
        question: str,
        model: str,
        cached: bool,
        input_tokens: int,
        output_tokens: int,
        cost_usd: float,
    ) -> None:
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "question": question,
            "model": model,
            "cached": cached,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cost_usd": cost_usd,
        }
        line = json.dumps(entry) + "\n"
        with self._lock:
            self.total_cost_usd += cost_usd
            log_dir = os.path.dirname(self.settings.log_file)
            if log_dir:
                os.makedirs(log_dir, exist_ok=True)
            with open(self.settings.log_file, "a", encoding="utf-8") as f:
                f.write(line)
                f.flush()


def _extract_tokens(usage_metadata: Any) -> tuple[int, int]:
    if usage_metadata is None:
        return 0, 0
    prompt_tokens = getattr(usage_metadata, "prompt_token_count", None) or 0
    candidates_tokens = getattr(usage_metadata, "candidates_token_count", None) or 0
    thoughts_tokens = getattr(usage_metadata, "thoughts_token_count", None) or 0
    return int(prompt_tokens), int(candidates_tokens) + int(thoughts_tokens)


def _compute_cost(
    input_tokens: int, output_tokens: int, price_in: float, price_out: float
) -> float:
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000.0


def _swallow_task_exception(task: asyncio.Task[Any]) -> None:
    if not task.cancelled():
        try:
            task.exception()
        except Exception:
            pass


async def _run_hedged(
    coro_first: Any,
    coro_second: Any,
    hedge_seconds: float,
) -> Any:
    """Run first task; if it fails or takes longer than hedge_seconds, start second too."""
    t1 = asyncio.create_task(coro_first())
    done, _ = await asyncio.wait({t1}, timeout=hedge_seconds)

    if t1 in done:
        exc = t1.exception()
        if exc is None:
            return t1.result()
        t2 = asyncio.create_task(coro_second())
        return await t2

    t2 = asyncio.create_task(coro_second())
    pending: set[asyncio.Task[Any]] = {t1, t2}
    last_exc: BaseException | None = None

    while pending:
        done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            exc = task.exception()
            if exc is None:
                for remaining in pending:
                    remaining.add_done_callback(_swallow_task_exception)
                return task.result()
            last_exc = exc

    assert last_exc is not None
    raise last_exc


async def _ask_non_streaming(
    state: ServiceState, question: str
) -> tuple[str, str, int, int, float]:
    client = state.get_client()
    s = state.settings

    async def call_model(
        model_name: str, price_in: float, price_out: float
    ) -> tuple[str, str, int, int, float]:
        resp = await client.aio.models.generate_content(
            model=model_name, contents=question
        )
        text = getattr(resp, "text", None) or ""
        in_tok, out_tok = _extract_tokens(getattr(resp, "usage_metadata", None))
        cost = _compute_cost(in_tok, out_tok, price_in, price_out)
        return text, model_name, in_tok, out_tok, cost

    return await _run_hedged(
        lambda: call_model(s.first_model, s.first_price_in, s.first_price_out),
        lambda: call_model(s.second_model, s.second_price_in, s.second_price_out),
        s.hedge_seconds,
    )


async def _start_hedged_stream(
    state: ServiceState, question: str
) -> tuple[Any, AsyncIterator[Any], str, float, float]:
    client = state.get_client()
    s = state.settings

    async def open_and_pull_first(
        model_name: str, price_in: float, price_out: float
    ) -> tuple[Any, AsyncIterator[Any], str, float, float]:
        stream = await client.aio.models.generate_content_stream(
            model=model_name, contents=question
        )
        it = aiter(stream)
        try:
            first_chunk = await anext(it)
        except StopAsyncIteration:
            first_chunk = None
        return first_chunk, it, model_name, price_in, price_out

    return await _run_hedged(
        lambda: open_and_pull_first(
            s.first_model, s.first_price_in, s.first_price_out
        ),
        lambda: open_and_pull_first(
            s.second_model, s.second_price_in, s.second_price_out
        ),
        s.hedge_seconds,
    )


def create_app(
    settings: Settings | None = None,
    client: Any | None = None,
) -> FastAPI:
    resolved_settings = settings or load_settings()
    state = ServiceState(resolved_settings, client=client)

    app = FastAPI()
    app.state.service = state

    @app.post("/ask")
    async def ask(req: AskRequest) -> Any:
        cached_answer = state.get_cached(req.question)
        if cached_answer is not None:
            state.record_request(
                question=req.question,
                model="cache",
                cached=True,
                input_tokens=0,
                output_tokens=0,
                cost_usd=0.0,
            )
            if req.stream:
                async def cached_sse() -> AsyncIterator[str]:
                    if cached_answer:
                        yield f"data: {json.dumps({'text': cached_answer})}\n\n"
                    yield "data: [DONE]\n\n"

                return StreamingResponse(cached_sse(), media_type="text/event-stream")
            return {"answer": cached_answer}

        if req.stream:
            try:
                first_chunk, it, model_name, price_in, price_out = (
                    await _start_hedged_stream(state, req.question)
                )
            except Exception as exc:
                raise HTTPException(status_code=502, detail=str(exc)) from exc

            async def sse_generator() -> AsyncIterator[str]:
                parts: list[str] = []
                last_usage: Any = None

                if first_chunk is not None:
                    usage = getattr(first_chunk, "usage_metadata", None)
                    if usage is not None:
                        last_usage = usage
                    piece = getattr(first_chunk, "text", None) or ""
                    if piece:
                        parts.append(piece)
                        yield f"data: {json.dumps({'text': piece})}\n\n"

                async for chunk in it:
                    usage = getattr(chunk, "usage_metadata", None)
                    if usage is not None:
                        last_usage = usage
                    piece = getattr(chunk, "text", None) or ""
                    if piece:
                        parts.append(piece)
                        yield f"data: {json.dumps({'text': piece})}\n\n"

                full_answer = "".join(parts)
                in_tok, out_tok = _extract_tokens(last_usage)
                cost = _compute_cost(in_tok, out_tok, price_in, price_out)
                state.set_cached(req.question, full_answer)
                state.record_request(
                    question=req.question,
                    model=model_name,
                    cached=False,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    cost_usd=cost,
                )
                yield "data: [DONE]\n\n"

            return StreamingResponse(sse_generator(), media_type="text/event-stream")

        try:
            answer, model_name, in_tok, out_tok, cost = await _ask_non_streaming(
                state, req.question
            )
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        state.set_cached(req.question, answer)
        state.record_request(
            question=req.question,
            model=model_name,
            cached=False,
            input_tokens=in_tok,
            output_tokens=out_tok,
            cost_usd=cost,
        )
        return {"answer": answer}

    @app.get("/stats")
    async def stats() -> dict[str, float]:
        with state._lock:
            return {"total_cost_usd": state.total_cost_usd}

    return app


app = create_app()
