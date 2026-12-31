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


class AskRequest(BaseModel):
    question: str
    stream: bool = False


class AllModelsFailedError(RuntimeError):
    def __init__(
        self,
        first_error: BaseException | None = None,
        second_error: BaseException | None = None,
    ) -> None:
        self.first_error = first_error
        self.second_error = second_error
        super().__init__(
            f"Both models failed (first={first_error!r}, second={second_error!r})"
        )


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw == "":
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
            first_model=os.environ.get("FIRST_MODEL", "gemini-2.5-flash"),
            second_model=os.environ.get("SECOND_MODEL", "gemini-2.5-flash-lite"),
            first_price_in=_env_float("FIRST_PRICE_IN", 0.0),
            first_price_out=_env_float("FIRST_PRICE_OUT", 0.0),
            second_price_in=_env_float("SECOND_PRICE_IN", 0.0),
            second_price_out=_env_float("SECOND_PRICE_OUT", 0.0),
            cache_seconds=_env_float("CACHE_SECONDS", 3600.0),
            log_file=os.environ.get("LOG_FILE", "requests.jsonl"),
            hedge_delay_seconds=_env_float("HEDGE_DELAY_SECONDS", 2.0),
        )

    def model_name(self, which: str) -> str:
        return self.first_model if which == "first" else self.second_model

    def prices(self, which: str) -> tuple[float, float]:
        if which == "first":
            return self.first_price_in, self.first_price_out
        return self.second_price_in, self.second_price_out


@dataclass
class _CacheEntry:
    answer: str
    expires_at: float


class AnswerCache:
    def __init__(
        self, ttl_seconds: float, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._ttl = ttl_seconds
        self._clock = clock
        self._store: dict[str, _CacheEntry] = {}

    def get(self, question: str) -> str | None:
        entry = self._store.get(question)
        if entry is None:
            return None
        if self._clock() >= entry.expires_at:
            self._store.pop(question, None)
            return None
        return entry.answer

    def set(self, question: str, answer: str) -> None:
        if self._ttl <= 0:
            return
        self._store[question] = _CacheEntry(
            answer=answer,
            expires_at=self._clock() + self._ttl,
        )


class CostTracker:
    def __init__(self, log_file: str | None) -> None:
        self._log_file = Path(log_file) if log_file else None
        self._lock = threading.Lock()
        self._total_cost_usd = 0.0

    @property
    def total_cost_usd(self) -> float:
        with self._lock:
            return self._total_cost_usd

    def record(
        self,
        *,
        question: str,
        model: str | None,
        stream: bool,
        cached: bool,
        input_tokens: int,
        output_tokens: int,
        cost_usd: float,
        error: str | None = None,
    ) -> None:
        entry: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "question": question,
            "model": model,
            "stream": stream,
            "cached": cached,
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


def extract_tokens(usage_metadata: Any) -> tuple[int, int]:
    if usage_metadata is None:
        return 0, 0
    input_tokens = int(getattr(usage_metadata, "prompt_token_count", None) or 0)
    candidates_tokens = int(
        getattr(usage_metadata, "candidates_token_count", None) or 0
    )
    thoughts_tokens = int(getattr(usage_metadata, "thoughts_token_count", None) or 0)
    return input_tokens, candidates_tokens + thoughts_tokens


def compute_cost_usd(
    usage_metadata: Any, price_in: float, price_out: float
) -> tuple[int, int, float]:
    in_tokens, out_tokens = extract_tokens(usage_metadata)
    cost = (in_tokens * price_in + out_tokens * price_out) / 1_000_000.0
    return in_tokens, out_tokens, cost


@dataclass
class _StreamStart:
    first_text: str | None
    usage_metadata: Any
    stream: AsyncIterator[Any]


async def _close_stream(stream_start: _StreamStart) -> None:
    aclose = getattr(stream_start.stream, "aclose", None)
    if callable(aclose):
        try:
            await aclose()
        except Exception:
            pass


async def _race_models(
    call_first: Callable[[], Awaitable[T]],
    call_second: Callable[[], Awaitable[T]],
    hedge_delay: float,
    cleanup_loser: Callable[[T], Awaitable[None]] | None = None,
) -> tuple[str, T]:
    t1 = asyncio.create_task(call_first())
    done, _ = await asyncio.wait({t1}, timeout=hedge_delay)

    if t1 in done:
        exc = t1.exception()
        if exc is None:
            return "first", t1.result()
        t2 = asyncio.create_task(call_second())
        try:
            res2 = await t2
            return "second", res2
        except Exception as exc2:
            raise AllModelsFailedError(first_error=exc, second_error=exc2) from exc2

    t2 = asyncio.create_task(call_second())
    pending: set[asyncio.Task[T]] = {t1, t2}
    errors: dict[str, BaseException] = {}

    while pending:
        done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
        ordered_done = [t for t in (t1, t2) if t in done]
        winner_which: str | None = None
        winner_result: T | None = None

        for task in ordered_done:
            which = "first" if task is t1 else "second"
            exc = task.exception()
            if exc is not None:
                errors[which] = exc
            elif winner_which is None:
                winner_which = which
                winner_result = task.result()
            elif cleanup_loser is not None:
                await cleanup_loser(task.result())

        if winner_which is not None:
            for loser in pending:
                loser.cancel()
                try:
                    loser_res = await loser
                except BaseException:
                    pass
                else:
                    if cleanup_loser is not None:
                        await cleanup_loser(loser_res)
            return winner_which, winner_result  # type: ignore[return-value]

    raise AllModelsFailedError(
        first_error=errors.get("first"),
        second_error=errors.get("second"),
    )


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
        self.cache = AnswerCache(settings.cache_seconds, clock=clock)
        self.tracker = CostTracker(settings.log_file)

    def _get_client(self) -> Any:
        if self._client is None:
            self._client = genai.Client()
        return self._client

    async def aclose(self) -> None:
        if self._owns_client and self._client is not None:
            aio = getattr(self._client, "aio", None)
            aclose = getattr(aio, "aclose", None)
            if callable(aclose):
                await aclose()

    async def ask(self, question: str) -> str:
        cached = self.cache.get(question)
        if cached is not None:
            self.tracker.record(
                question=question,
                model=None,
                stream=False,
                cached=True,
                input_tokens=0,
                output_tokens=0,
                cost_usd=0.0,
            )
            return cached

        client = self._get_client()

        async def call_model(model_name: str) -> Any:
            return await client.aio.models.generate_content(
                model=model_name,
                contents=question,
            )

        try:
            which, response = await _race_models(
                lambda: call_model(self.settings.first_model),
                lambda: call_model(self.settings.second_model),
                self.settings.hedge_delay_seconds,
            )
        except AllModelsFailedError as exc:
            self.tracker.record(
                question=question,
                model=None,
                stream=False,
                cached=False,
                input_tokens=0,
                output_tokens=0,
                cost_usd=0.0,
                error=str(exc),
            )
            raise

        answer = response.text or ""
        model_name = self.settings.model_name(which)
        price_in, price_out = self.settings.prices(which)
        in_tokens, out_tokens, cost_usd = compute_cost_usd(
            getattr(response, "usage_metadata", None), price_in, price_out
        )

        self.cache.set(question, answer)
        self.tracker.record(
            question=question,
            model=model_name,
            stream=False,
            cached=False,
            input_tokens=in_tokens,
            output_tokens=out_tokens,
            cost_usd=cost_usd,
        )
        return answer

    async def start_stream(self, question: str) -> AsyncIterator[str]:
        cached = self.cache.get(question)
        if cached is not None:
            async def cached_events() -> AsyncIterator[str]:
                if cached:
                    yield f"data: {json.dumps({'text': cached})}\n\n"
                self.tracker.record(
                    question=question,
                    model=None,
                    stream=True,
                    cached=True,
                    input_tokens=0,
                    output_tokens=0,
                    cost_usd=0.0,
                )
                yield "data: [DONE]\n\n"

            return cached_events()

        client = self._get_client()

        async def open_and_pull_first(model_name: str) -> _StreamStart:
            stream = await client.aio.models.generate_content_stream(
                model=model_name,
                contents=question,
            )
            usage = None
            async for chunk in stream:
                chunk_usage = getattr(chunk, "usage_metadata", None)
                if chunk_usage is not None:
                    usage = chunk_usage
                text = chunk.text
                if text:
                    return _StreamStart(
                        first_text=text,
                        usage_metadata=usage,
                        stream=stream,
                    )
            return _StreamStart(
                first_text=None,
                usage_metadata=usage,
                stream=stream,
            )

        try:
            which, started = await _race_models(
                lambda: open_and_pull_first(self.settings.first_model),
                lambda: open_and_pull_first(self.settings.second_model),
                self.settings.hedge_delay_seconds,
                cleanup_loser=_close_stream,
            )
        except AllModelsFailedError as exc:
            self.tracker.record(
                question=question,
                model=None,
                stream=True,
                cached=False,
                input_tokens=0,
                output_tokens=0,
                cost_usd=0.0,
                error=str(exc),
            )
            raise

        model_name = self.settings.model_name(which)
        price_in, price_out = self.settings.prices(which)

        async def live_events() -> AsyncIterator[str]:
            parts: list[str] = []
            usage = started.usage_metadata
            stream_error: str | None = None
            recorded = False
            try:
                if started.first_text:
                    parts.append(started.first_text)
                    yield f"data: {json.dumps({'text': started.first_text})}\n\n"
                async for chunk in started.stream:
                    chunk_usage = getattr(chunk, "usage_metadata", None)
                    if chunk_usage is not None:
                        usage = chunk_usage
                    text = chunk.text
                    if text:
                        parts.append(text)
                        yield f"data: {json.dumps({'text': text})}\n\n"
                self.cache.set(question, "".join(parts))
                in_tokens, out_tokens, cost_usd = compute_cost_usd(
                    usage, price_in, price_out
                )
                self.tracker.record(
                    question=question,
                    model=model_name,
                    stream=True,
                    cached=False,
                    input_tokens=in_tokens,
                    output_tokens=out_tokens,
                    cost_usd=cost_usd,
                )
                recorded = True
                yield "data: [DONE]\n\n"
            except Exception as exc:
                stream_error = str(exc)
                raise
            finally:
                await _close_stream(started)
                if not recorded:
                    in_tokens, out_tokens, cost_usd = compute_cost_usd(
                        usage, price_in, price_out
                    )
                    self.tracker.record(
                        question=question,
                        model=model_name,
                        stream=True,
                        cached=False,
                        input_tokens=in_tokens,
                        output_tokens=out_tokens,
                        cost_usd=cost_usd,
                        error=stream_error,
                    )

        return live_events()


def create_app(
    settings: Settings | None = None,
    client: Any | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> FastAPI:
    cfg = settings or Settings.from_env()
    service = AnswerService(cfg, client=client, clock=clock)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await service.aclose()

    application = FastAPI(lifespan=lifespan)
    application.state.service = service

    @application.post("/ask")
    async def ask(req: AskRequest) -> Any:
        if req.stream:
            try:
                event_stream = await service.start_stream(req.question)
            except AllModelsFailedError as exc:
                raise HTTPException(status_code=502, detail=str(exc)) from exc
            return StreamingResponse(
                event_stream,
                media_type="text/event-stream",
                headers={
                    "Cache-Control": "no-cache",
                    "X-Accel-Buffering": "no",
                },
            )

        try:
            answer = await service.ask(req.question)
        except AllModelsFailedError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return {"answer": answer}

    @application.get("/stats")
    async def stats() -> dict[str, float]:
        return {"total_cost_usd": service.tracker.total_cost_usd}

    return application


app = create_app()
