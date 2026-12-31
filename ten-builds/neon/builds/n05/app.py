from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from collections.abc import AsyncIterator, Callable, Coroutine
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, TypeVar

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from google import genai
from pydantic import BaseModel

T = TypeVar("T")
ModelSlot = Literal["first", "second"]


@dataclass(frozen=True)
class Config:
    first_model: str
    second_model: str
    first_price_in: float
    first_price_out: float
    second_price_in: float
    second_price_out: float
    cache_seconds: float = 3600.0
    log_file: str | None = None
    hedge_delay_seconds: float = 2.0

    @classmethod
    def from_env(cls) -> Config:
        cache_raw = os.environ.get("CACHE_SECONDS", "").strip()
        cache_seconds = float(cache_raw) if cache_raw else 3600.0
        log_file = os.environ.get("LOG_FILE", "").strip() or None
        return cls(
            first_model=os.environ.get("FIRST_MODEL", ""),
            second_model=os.environ.get("SECOND_MODEL", ""),
            first_price_in=float(os.environ.get("FIRST_PRICE_IN", "0") or 0),
            first_price_out=float(os.environ.get("FIRST_PRICE_OUT", "0") or 0),
            second_price_in=float(os.environ.get("SECOND_PRICE_IN", "0") or 0),
            second_price_out=float(os.environ.get("SECOND_PRICE_OUT", "0") or 0),
            cache_seconds=cache_seconds,
            log_file=log_file,
        )

    def model_for(self, slot: ModelSlot) -> str:
        return self.first_model if slot == "first" else self.second_model

    def prices_for(self, slot: ModelSlot) -> tuple[float, float]:
        if slot == "first":
            return self.first_price_in, self.first_price_out
        return self.second_price_in, self.second_price_out


class AnswerCache:
    def __init__(
        self,
        ttl_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl_seconds = ttl_seconds
        self._clock = clock
        self._entries: dict[str, tuple[str, float]] = {}

    def get(self, question: str) -> str | None:
        if self._ttl_seconds <= 0:
            return None
        entry = self._entries.get(question)
        if entry is None:
            return None
        answer, expires_at = entry
        if self._clock() >= expires_at:
            self._entries.pop(question, None)
            return None
        return answer

    def set(self, question: str, answer: str) -> None:
        if self._ttl_seconds <= 0:
            return
        self._entries[question] = (answer, self._clock() + self._ttl_seconds)


class CostTracker:
    def __init__(self, log_file: str | None) -> None:
        self._log_file = Path(log_file) if log_file else None
        self._total_cost_usd: float = 0.0
        self._lock = threading.Lock()

    @property
    def total_cost_usd(self) -> float:
        with self._lock:
            return self._total_cost_usd

    def record(
        self,
        *,
        cost_usd: float,
        question: str,
        model: str | None,
        cached: bool,
        stream: bool,
        input_tokens: int = 0,
        output_tokens: int = 0,
        error: str | None = None,
    ) -> None:
        entry: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "question": question,
            "model": model,
            "cached": cached,
            "stream": stream,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cost_usd": cost_usd,
        }
        if error is not None:
            entry["error"] = error

        line = json.dumps(entry) + "\n"
        with self._lock:
            self._total_cost_usd += cost_usd
            if self._log_file is not None:
                self._log_file.parent.mkdir(parents=True, exist_ok=True)
                with self._log_file.open("a", encoding="utf-8") as fh:
                    fh.write(line)
                    fh.flush()


def extract_token_counts(usage_metadata: Any) -> tuple[int, int]:
    if usage_metadata is None:
        return 0, 0
    input_tokens = int(getattr(usage_metadata, "prompt_token_count", None) or 0)
    candidates_tokens = int(
        getattr(usage_metadata, "candidates_token_count", None) or 0
    )
    thoughts_tokens = int(getattr(usage_metadata, "thoughts_token_count", None) or 0)
    return input_tokens, candidates_tokens + thoughts_tokens


def calculate_cost_usd(
    input_tokens: int,
    output_tokens: int,
    price_in: float,
    price_out: float,
) -> float:
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000


async def _cancel_task(task: asyncio.Task[Any]) -> None:
    if not task.done():
        task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):
            pass
    else:
        # Retrieve any exception so Python does not warn about unretrieved task exceptions.
        if not task.cancelled():
            task.exception()


async def hedged_race(
    first_fn: Callable[[], Coroutine[Any, Any, T]],
    second_fn: Callable[[], Coroutine[Any, Any, T]],
    delay_seconds: float,
    on_discard: Callable[[T], Coroutine[Any, Any, None]] | None = None,
) -> tuple[ModelSlot, T]:
    """Run first_fn; if it fails or doesn't finish within delay_seconds, also run second_fn.

    When delay_seconds elapses, first_fn keeps running alongside second_fn and whichever
    succeeds first wins.
    """
    first_task: asyncio.Task[T] = asyncio.create_task(first_fn())

    done, _ = await asyncio.wait({first_task}, timeout=delay_seconds)
    if done:
        try:
            return "first", first_task.result()
        except Exception:
            second_result = await second_fn()
            return "second", second_result

    second_task: asyncio.Task[T] = asyncio.create_task(second_fn())
    tasks: dict[asyncio.Task[T], ModelSlot] = {
        first_task: "first",
        second_task: "second",
    }
    pending: set[asyncio.Task[T]] = {first_task, second_task}
    last_error: Exception | None = None

    while pending:
        done, pending = await asyncio.wait(
            pending, return_when=asyncio.FIRST_COMPLETED
        )
        for task in done:
            slot = tasks[task]
            try:
                result = task.result()
            except Exception as exc:
                last_error = exc
                continue
            for other in pending:
                await _cancel_task(other)
            for other in done:
                if other is not task:
                    if not other.cancelled() and other.exception() is None:
                        if on_discard is not None:
                            await on_discard(other.result())
                    else:
                        await _cancel_task(other)
            return slot, result

    assert last_error is not None
    raise last_error


async def _close_started_stream(started: _StartedStream) -> None:
    aclose = getattr(started.iterator, "aclose", None)
    if callable(aclose):
        try:
            await aclose()
        except Exception:
            pass


@dataclass
class _StartedStream:
    first_text: str | None
    iterator: AsyncIterator[Any]
    input_tokens: int
    output_tokens: int
    exhausted: bool


def _merge_usage(
    input_tokens: int,
    output_tokens: int,
    usage_metadata: Any,
) -> tuple[int, int]:
    if usage_metadata is None:
        return input_tokens, output_tokens
    in_t, out_t = extract_token_counts(usage_metadata)
    if getattr(usage_metadata, "prompt_token_count", None) is not None:
        input_tokens = in_t
    if (
        getattr(usage_metadata, "candidates_token_count", None) is not None
        or getattr(usage_metadata, "thoughts_token_count", None) is not None
    ):
        output_tokens = out_t
    return input_tokens, output_tokens


async def _start_stream(
    client: Any,
    model: str,
    question: str,
) -> _StartedStream:
    stream = await client.aio.models.generate_content_stream(
        model=model,
        contents=question,
    )
    iterator = aiter(stream)
    input_tokens = 0
    output_tokens = 0
    try:
        while True:
            try:
                chunk = await anext(iterator)
            except StopAsyncIteration:
                return _StartedStream(
                    first_text=None,
                    iterator=iterator,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    exhausted=True,
                )
            input_tokens, output_tokens = _merge_usage(
                input_tokens,
                output_tokens,
                getattr(chunk, "usage_metadata", None),
            )
            text = getattr(chunk, "text", None)
            if text:
                return _StartedStream(
                    first_text=text,
                    iterator=iterator,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    exhausted=False,
                )
    except asyncio.CancelledError:
        aclose = getattr(iterator, "aclose", None)
        if callable(aclose):
            try:
                await aclose()
            except Exception:
                pass
        raise


class AskRequest(BaseModel):
    question: str
    stream: bool = False


def create_app(
    config: Config | None = None,
    client: Any | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> FastAPI:
    cfg = config if config is not None else Config.from_env()
    cache = AnswerCache(ttl_seconds=cfg.cache_seconds, clock=clock)
    tracker = CostTracker(log_file=cfg.log_file)
    state: dict[str, Any] = {"client": client, "owns_client": client is None}

    def get_client() -> Any:
        if state["client"] is None:
            state["client"] = genai.Client()
        return state["client"]

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            yield
        finally:
            if state["owns_client"] and state["client"] is not None:
                aio = getattr(state["client"], "aio", None)
                aclose = getattr(aio, "aclose", None)
                if callable(aclose):
                    await aclose()
                close = getattr(state["client"], "close", None)
                if callable(close):
                    close()

    app = FastAPI(lifespan=lifespan)

    @app.post("/ask")
    async def ask(req: AskRequest):
        cached_answer = cache.get(req.question)
        if cached_answer is not None:
            tracker.record(
                cost_usd=0.0,
                question=req.question,
                model=None,
                cached=True,
                stream=req.stream,
            )
            if req.stream:
                async def cached_events() -> AsyncIterator[str]:
                    if cached_answer:
                        yield f"data: {json.dumps({'text': cached_answer})}\n\n"
                    yield "data: [DONE]\n\n"

                return StreamingResponse(
                    cached_events(),
                    media_type="text/event-stream",
                    headers={
                        "Cache-Control": "no-cache",
                        "X-Accel-Buffering": "no",
                    },
                )
            return {"answer": cached_answer}

        gemini_client = get_client()

        if not req.stream:
            try:
                slot, response = await hedged_race(
                    lambda: gemini_client.aio.models.generate_content(
                        model=cfg.first_model,
                        contents=req.question,
                    ),
                    lambda: gemini_client.aio.models.generate_content(
                        model=cfg.second_model,
                        contents=req.question,
                    ),
                    cfg.hedge_delay_seconds,
                )
            except Exception as exc:
                tracker.record(
                    cost_usd=0.0,
                    question=req.question,
                    model=None,
                    cached=False,
                    stream=False,
                    error=str(exc),
                )
                raise HTTPException(
                    status_code=502,
                    detail=f"Both models failed: {exc}",
                ) from exc

            answer = getattr(response, "text", None) or ""
            input_tokens, output_tokens = extract_token_counts(
                getattr(response, "usage_metadata", None)
            )
            price_in, price_out = cfg.prices_for(slot)
            cost_usd = calculate_cost_usd(
                input_tokens, output_tokens, price_in, price_out
            )
            cache.set(req.question, answer)
            tracker.record(
                cost_usd=cost_usd,
                question=req.question,
                model=cfg.model_for(slot),
                cached=False,
                stream=False,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )
            return {"answer": answer}

        try:
            slot, started = await hedged_race(
                lambda: _start_stream(gemini_client, cfg.first_model, req.question),
                lambda: _start_stream(gemini_client, cfg.second_model, req.question),
                cfg.hedge_delay_seconds,
                on_discard=_close_started_stream,
            )
        except Exception as exc:
            tracker.record(
                cost_usd=0.0,
                question=req.question,
                model=None,
                cached=False,
                stream=True,
                error=str(exc),
            )
            raise HTTPException(
                status_code=502,
                detail=f"Both models failed: {exc}",
            ) from exc

        async def event_stream() -> AsyncIterator[str]:
            parts: list[str] = []
            input_tokens = started.input_tokens
            output_tokens = started.output_tokens
            completed = False
            try:
                if started.first_text:
                    parts.append(started.first_text)
                    yield f"data: {json.dumps({'text': started.first_text})}\n\n"

                if not started.exhausted:
                    async for chunk in started.iterator:
                        input_tokens, output_tokens = _merge_usage(
                            input_tokens,
                            output_tokens,
                            getattr(chunk, "usage_metadata", None),
                        )
                        text = getattr(chunk, "text", None)
                        if text:
                            parts.append(text)
                            yield f"data: {json.dumps({'text': text})}\n\n"

                completed = True
                yield "data: [DONE]\n\n"
            finally:
                price_in, price_out = cfg.prices_for(slot)
                cost_usd = calculate_cost_usd(
                    input_tokens, output_tokens, price_in, price_out
                )
                if completed:
                    cache.set(req.question, "".join(parts))
                tracker.record(
                    cost_usd=cost_usd,
                    question=req.question,
                    model=cfg.model_for(slot),
                    cached=False,
                    stream=True,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    error=None if completed else "stream interrupted",
                )

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/stats")
    async def stats():
        return {"total_cost_usd": tracker.total_cost_usd}

    return app


app = create_app()
