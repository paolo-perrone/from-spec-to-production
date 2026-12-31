from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import threading
import time
from typing import Any, AsyncIterator, Awaitable, Callable, TypeVar

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from google import genai
from pydantic import BaseModel

T = TypeVar("T")


def _parse_float_env(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return float(raw)


@dataclass(frozen=True)
class Settings:
    first_model: str
    second_model: str
    first_price_in: float
    first_price_out: float
    second_price_in: float
    second_price_out: float
    cache_seconds: float = 3600.0
    log_file: str = "requests.jsonl"
    hedge_delay_seconds: float = 2.0

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            first_model=os.environ.get("FIRST_MODEL", ""),
            second_model=os.environ.get("SECOND_MODEL", ""),
            first_price_in=_parse_float_env("FIRST_PRICE_IN", 0.0),
            first_price_out=_parse_float_env("FIRST_PRICE_OUT", 0.0),
            second_price_in=_parse_float_env("SECOND_PRICE_IN", 0.0),
            second_price_out=_parse_float_env("SECOND_PRICE_OUT", 0.0),
            cache_seconds=_parse_float_env("CACHE_SECONDS", 3600.0),
            log_file=os.environ.get("LOG_FILE") or "requests.jsonl",
            hedge_delay_seconds=2.0,
        )

    def prices_for(self, model: str) -> tuple[float, float]:
        if model == self.first_model:
            return self.first_price_in, self.first_price_out
        if model == self.second_model:
            return self.second_price_in, self.second_price_out
        return 0.0, 0.0


class AskRequest(BaseModel):
    question: str
    stream: bool = False


class AskResponse(BaseModel):
    answer: str


class StatsResponse(BaseModel):
    total_cost_usd: float


@dataclass
class _ModelAnswer:
    model: str
    text: str
    usage: Any


@dataclass
class _StreamStart:
    model: str
    stream: AsyncIterator[Any]
    first_text: str
    last_usage: Any
    exhausted: bool


class TTLCache:
    def __init__(self, ttl_seconds: float, clock: Callable[[], float] = time.monotonic) -> None:
        self._ttl_seconds = ttl_seconds
        self._clock = clock
        self._entries: dict[str, tuple[str, float]] = {}

    def get(self, key: str) -> str | None:
        if self._ttl_seconds <= 0:
            return None
        entry = self._entries.get(key)
        if entry is None:
            return None
        value, expires_at = entry
        if self._clock() >= expires_at:
            self._entries.pop(key, None)
            return None
        return value

    def set(self, key: str, value: str) -> None:
        if self._ttl_seconds <= 0:
            return
        self._entries[key] = (value, self._clock() + self._ttl_seconds)


class CostTracker:
    def __init__(self, log_file: str) -> None:
        self._log_file = Path(log_file)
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
            self._log_file.parent.mkdir(parents=True, exist_ok=True)
            with self._log_file.open("a", encoding="utf-8") as fh:
                fh.write(line)


def extract_token_counts(usage: Any) -> tuple[int, int]:
    if usage is None:
        return 0, 0
    prompt_tokens = int(getattr(usage, "prompt_token_count", None) or 0)
    candidates_tokens = int(getattr(usage, "candidates_token_count", None) or 0)
    thoughts_tokens = int(getattr(usage, "thoughts_token_count", None) or 0)
    return prompt_tokens, candidates_tokens + thoughts_tokens


def compute_cost_usd(settings: Settings, model: str, usage: Any) -> tuple[float, int, int]:
    in_tokens, out_tokens = extract_token_counts(usage)
    price_in, price_out = settings.prices_for(model)
    cost = (in_tokens * price_in + out_tokens * price_out) / 1_000_000.0
    return cost, in_tokens, out_tokens


async def _cancel_and_drain(tasks: set[asyncio.Task[Any]]) -> None:
    if not tasks:
        return
    for task in tasks:
        if not task.done():
            task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


async def _close_stream_quietly(stream: Any) -> None:
    aclose = getattr(stream, "aclose", None)
    if callable(aclose):
        try:
            await aclose()
        except Exception:
            pass


async def _hedged_race(
    first_coro_factory: Callable[[], Awaitable[T]],
    second_coro_factory: Callable[[], Awaitable[T]] | None,
    hedge_delay: float,
    on_discard: Callable[[T], Awaitable[None]] | None = None,
) -> tuple[T, list[T]]:
    """Run the first model; if it fails or takes longer than hedge_delay, also run the second.

    Returns (winner_result, other_completed_results).
    """
    task1: asyncio.Task[T] = asyncio.create_task(first_coro_factory())

    if second_coro_factory is None:
        return await task1, []

    done, pending = await asyncio.wait({task1}, timeout=hedge_delay)

    if task1 in done:
        exc1 = task1.exception()
        if exc1 is None:
            return task1.result(), []
        # First model failed within hedge_delay -> immediately try second model
        task2: asyncio.Task[T] = asyncio.create_task(second_coro_factory())
        try:
            return await task2, []
        except Exception as exc2:
            raise RuntimeError(f"Both models failed: first={exc1!r}, second={exc2!r}") from exc2

    # Nothing came back after hedge_delay: start second model while keeping first running
    task2 = asyncio.create_task(second_coro_factory())
    active: set[asyncio.Task[T]] = {task1, task2}
    errors: list[BaseException] = []

    while active:
        done, active = await asyncio.wait(active, return_when=asyncio.FIRST_COMPLETED)
        winners: list[T] = []
        for finished in done:
            exc = finished.exception()
            if exc is not None:
                errors.append(exc)
            else:
                winners.append(finished.result())

        if winners:
            await _cancel_and_drain(active)
            winner = winners[0]
            extras = winners[1:]
            if on_discard is not None:
                for extra in extras:
                    await on_discard(extra)
            return winner, extras

    raise RuntimeError(f"Both models failed: {errors!r}")


class AnswerService:
    def __init__(
        self,
        settings: Settings,
        client: Any | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.settings = settings
        self._client = client
        self._owns_client = client is None
        self.cache = TTLCache(settings.cache_seconds, clock=clock)
        self.tracker = CostTracker(settings.log_file)

    def _get_client(self) -> Any:
        if self._client is None:
            self._client = genai.Client()
        return self._client

    async def close(self) -> None:
        if self._owns_client and self._client is not None:
            aio = getattr(self._client, "aio", None)
            aclose = getattr(aio, "aclose", None)
            if callable(aclose):
                try:
                    await aclose()
                except Exception:
                    pass

    async def _call_generate(self, model: str, question: str) -> _ModelAnswer:
        client = self._get_client()
        response = await client.aio.models.generate_content(
            model=model,
            contents=question,
        )
        return _ModelAnswer(
            model=model,
            text=response.text or "",
            usage=getattr(response, "usage_metadata", None),
        )

    async def _start_stream(self, model: str, question: str) -> _StreamStart:
        client = self._get_client()
        stream: AsyncIterator[Any] | None = None
        last_usage: Any = None
        try:
            stream = await client.aio.models.generate_content_stream(
                model=model,
                contents=question,
            )
            async for chunk in stream:
                usage = getattr(chunk, "usage_metadata", None)
                if usage is not None:
                    last_usage = usage
                text = chunk.text or ""
                if text:
                    return _StreamStart(
                        model=model,
                        stream=stream,
                        first_text=text,
                        last_usage=last_usage,
                        exhausted=False,
                    )
            return _StreamStart(
                model=model,
                stream=stream,
                first_text="",
                last_usage=last_usage,
                exhausted=True,
            )
        except BaseException:
            if stream is not None:
                await _close_stream_quietly(stream)
            raise

    async def ask(self, question: str) -> str:
        cached = self.cache.get(question)
        if cached is not None:
            self.tracker.record(
                cost_usd=0.0,
                question=question,
                model=None,
                cached=True,
                stream=False,
            )
            return cached

        second_factory = (
            (lambda: self._call_generate(self.settings.second_model, question))
            if self.settings.second_model
            else None
        )
        try:
            winner, extras = await _hedged_race(
                lambda: self._call_generate(self.settings.first_model, question),
                second_factory,
                self.settings.hedge_delay_seconds,
            )
        except Exception as exc:
            self.tracker.record(
                cost_usd=0.0,
                question=question,
                model=None,
                cached=False,
                stream=False,
                error=str(exc),
            )
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        total_cost, in_tokens, out_tokens = compute_cost_usd(
            self.settings, winner.model, winner.usage
        )
        for extra in extras:
            extra_cost, extra_in, extra_out = compute_cost_usd(
                self.settings, extra.model, extra.usage
            )
            total_cost += extra_cost
            in_tokens += extra_in
            out_tokens += extra_out

        self.cache.set(question, winner.text)
        self.tracker.record(
            cost_usd=total_cost,
            question=question,
            model=winner.model,
            cached=False,
            stream=False,
            input_tokens=in_tokens,
            output_tokens=out_tokens,
        )
        return winner.text

    async def ask_stream(self, question: str) -> AsyncIterator[str]:
        cached = self.cache.get(question)
        if cached is not None:
            self.tracker.record(
                cost_usd=0.0,
                question=question,
                model=None,
                cached=True,
                stream=True,
            )

            async def _cached_events() -> AsyncIterator[str]:
                if cached:
                    yield f"data: {json.dumps({'text': cached})}\n\n"
                yield "data: [DONE]\n\n"

            return _cached_events()

        second_factory = (
            (lambda: self._start_stream(self.settings.second_model, question))
            if self.settings.second_model
            else None
        )

        async def _discard_stream(extra: _StreamStart) -> None:
            await _close_stream_quietly(extra.stream)

        try:
            winner, extras = await _hedged_race(
                lambda: self._start_stream(self.settings.first_model, question),
                second_factory,
                self.settings.hedge_delay_seconds,
                on_discard=_discard_stream,
            )
        except Exception as exc:
            self.tracker.record(
                cost_usd=0.0,
                question=question,
                model=None,
                cached=False,
                stream=True,
                error=str(exc),
            )
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        extra_cost = 0.0
        extra_in = 0
        extra_out = 0
        for extra in extras:
            c, i, o = compute_cost_usd(self.settings, extra.model, extra.last_usage)
            extra_cost += c
            extra_in += i
            extra_out += o

        async def _live_events() -> AsyncIterator[str]:
            parts: list[str] = []
            last_usage = winner.last_usage
            completed = False
            stream_error: str | None = None
            try:
                if winner.first_text:
                    parts.append(winner.first_text)
                    yield f"data: {json.dumps({'text': winner.first_text})}\n\n"

                if not winner.exhausted:
                    async for chunk in winner.stream:
                        usage = getattr(chunk, "usage_metadata", None)
                        if usage is not None:
                            last_usage = usage
                        text = chunk.text or ""
                        if text:
                            parts.append(text)
                            yield f"data: {json.dumps({'text': text})}\n\n"

                completed = True
            except Exception as exc:
                stream_error = str(exc)
                raise
            finally:
                await _close_stream_quietly(winner.stream)
                cost, in_tokens, out_tokens = compute_cost_usd(
                    self.settings, winner.model, last_usage
                )
                total_cost = cost + extra_cost
                total_in = in_tokens + extra_in
                total_out = out_tokens + extra_out
                if completed:
                    self.cache.set(question, "".join(parts))
                self.tracker.record(
                    cost_usd=total_cost,
                    question=question,
                    model=winner.model,
                    cached=False,
                    stream=True,
                    input_tokens=total_in,
                    output_tokens=total_out,
                    error=stream_error,
                )

            yield "data: [DONE]\n\n"

        return _live_events()


def create_app(
    settings: Settings | None = None,
    client: Any | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> FastAPI:
    resolved_settings = settings if settings is not None else Settings.from_env()
    service = AnswerService(resolved_settings, client=client, clock=clock)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await service.close()

    application = FastAPI(lifespan=lifespan)
    application.state.service = service

    @application.post("/ask")
    async def post_ask(req: AskRequest) -> Any:
        if req.stream:
            events = await service.ask_stream(req.question)
            return StreamingResponse(
                events,
                media_type="text/event-stream",
                headers={
                    "Cache-Control": "no-cache",
                    "X-Accel-Buffering": "no",
                },
            )
        answer = await service.ask(req.question)
        return {"answer": answer}

    @application.get("/stats", response_model=StatsResponse)
    async def get_stats() -> StatsResponse:
        return StatsResponse(total_cost_usd=service.tracker.total_cost_usd)

    return application


app = create_app()
