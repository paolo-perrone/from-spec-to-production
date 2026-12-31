from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, AsyncIterator, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from google import genai
from pydantic import BaseModel


DEFAULT_CACHE_SECONDS = 3600.0
DEFAULT_HEDGE_DELAY_SECONDS = 2.0


@dataclass(frozen=True)
class ModelConfig:
    name: str
    price_in: float
    price_out: float


@dataclass(frozen=True)
class Settings:
    first_model: ModelConfig
    second_model: ModelConfig
    cache_seconds: float
    log_file: Optional[str]
    hedge_delay_seconds: float = DEFAULT_HEDGE_DELAY_SECONDS

    @classmethod
    def from_env(cls) -> "Settings":
        raw_cache = os.environ.get("CACHE_SECONDS")
        cache_seconds = (
            float(raw_cache)
            if raw_cache not in (None, "")
            else DEFAULT_CACHE_SECONDS
        )
        raw_hedge = os.environ.get("HEDGE_DELAY_SECONDS")
        hedge_delay = (
            float(raw_hedge)
            if raw_hedge not in (None, "")
            else DEFAULT_HEDGE_DELAY_SECONDS
        )
        return cls(
            first_model=ModelConfig(
                name=os.environ.get("FIRST_MODEL", ""),
                price_in=float(os.environ.get("FIRST_PRICE_IN") or 0.0),
                price_out=float(os.environ.get("FIRST_PRICE_OUT") or 0.0),
            ),
            second_model=ModelConfig(
                name=os.environ.get("SECOND_MODEL", ""),
                price_in=float(os.environ.get("SECOND_PRICE_IN") or 0.0),
                price_out=float(os.environ.get("SECOND_PRICE_OUT") or 0.0),
            ),
            cache_seconds=cache_seconds,
            log_file=os.environ.get("LOG_FILE") or None,
            hedge_delay_seconds=hedge_delay,
        )


def compute_cost_usd(
    usage_metadata: Any, price_in: float, price_out: float
) -> float:
    if usage_metadata is None:
        return 0.0
    prompt_tokens = getattr(usage_metadata, "prompt_token_count", None) or 0
    candidates_tokens = getattr(usage_metadata, "candidates_token_count", None) or 0
    thoughts_tokens = getattr(usage_metadata, "thoughts_token_count", None) or 0
    output_tokens = candidates_tokens + thoughts_tokens
    return (prompt_tokens * price_in + output_tokens * price_out) / 1_000_000.0


def extract_finish_reason(response: Any) -> Optional[str]:
    candidates = getattr(response, "candidates", None)
    if not candidates:
        return None
    finish_reason = getattr(candidates[0], "finish_reason", None)
    if finish_reason is None:
        return None
    value = getattr(finish_reason, "value", finish_reason)
    return str(value)


def is_prompt_blocked(response: Any) -> bool:
    prompt_feedback = getattr(response, "prompt_feedback", None)
    if prompt_feedback is not None:
        block_reason = getattr(prompt_feedback, "block_reason", None)
        if block_reason is not None:
            val = getattr(block_reason, "value", str(block_reason))
            if val and val != "BLOCKED_REASON_UNSPECIFIED":
                return True
    return False


def is_complete_finish_reason(finish_reason: Optional[str]) -> bool:
    return finish_reason == "STOP"


@dataclass
class _CacheEntry:
    answer: str
    expires_at: float


class AnswerCache:
    """In-memory TTL cache keyed by question with race-safe expiry."""

    def __init__(self, ttl_seconds: float) -> None:
        self._ttl_seconds = ttl_seconds
        self._store: dict[str, _CacheEntry] = {}
        self._lock = threading.Lock()

    def get(self, question: str) -> Optional[str]:
        now = time.monotonic()
        with self._lock:
            entry = self._store.get(question)
            if entry is None:
                return None
            if now >= entry.expires_at:
                # Identity-checked removal prevents evicting a concurrently refreshed entry.
                if self._store.get(question) is entry:
                    self._store.pop(question, None)
                return None
            return entry.answer

    def set(self, question: str, answer: str) -> None:
        if self._ttl_seconds <= 0:
            return
        expires_at = time.monotonic() + self._ttl_seconds
        with self._lock:
            self._store[question] = _CacheEntry(answer=answer, expires_at=expires_at)


class CostStats:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._total_cost_usd: float = 0.0

    def add(self, cost_usd: float) -> None:
        if cost_usd <= 0.0:
            return
        with self._lock:
            self._total_cost_usd += cost_usd

    @property
    def total_cost_usd(self) -> float:
        with self._lock:
            return self._total_cost_usd


class RequestLogger:
    def __init__(self, log_file: Optional[str]) -> None:
        self._log_file = log_file
        self._lock = threading.Lock()

    def write(self, record: dict[str, Any]) -> None:
        if not self._log_file:
            return
        line = json.dumps(record, ensure_ascii=False) + "\n"
        path = Path(self._log_file)
        with self._lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write(line)
                f.flush()


class RequestTracker:
    """Tracks all model calls started by a single HTTP request and logs one JSON line once all settle."""

    def __init__(
        self,
        logger: RequestLogger,
        question: str,
        stream: bool,
    ) -> None:
        self._logger = logger
        self._question = question
        self._stream = stream
        self._lock = threading.Lock()
        self._cost_usd: float = 0.0
        self._pending_calls: int = 0
        self._sealed: bool = False
        self._logged: bool = False
        self._cached: bool = False
        self._model: Optional[str] = None

    def register_call(self) -> None:
        with self._lock:
            self._pending_calls += 1

    def record_call_finished(self, cost_usd: float) -> None:
        record_to_write: Optional[dict[str, Any]] = None
        with self._lock:
            self._cost_usd += cost_usd
            self._pending_calls -= 1
            if self._sealed and self._pending_calls == 0 and not self._logged:
                self._logged = True
                record_to_write = self._build_record()
        if record_to_write is not None:
            self._logger.write(record_to_write)

    def set_outcome(self, *, cached: bool = False, model: Optional[str] = None) -> None:
        with self._lock:
            self._cached = cached
            if model is not None:
                self._model = model

    def seal(self) -> None:
        record_to_write: Optional[dict[str, Any]] = None
        with self._lock:
            self._sealed = True
            if self._pending_calls == 0 and not self._logged:
                self._logged = True
                record_to_write = self._build_record()
        if record_to_write is not None:
            self._logger.write(record_to_write)

    def _build_record(self) -> dict[str, Any]:
        return {
            "timestamp": time.time(),
            "question": self._question,
            "stream": self._stream,
            "cached": self._cached,
            "model": self._model,
            "cost_usd": self._cost_usd,
        }


@dataclass
class NonStreamResult:
    model_name: str
    text: Optional[str]
    finish_reason: Optional[str]
    cost_usd: float
    error: Optional[Exception] = None

    @property
    def ok(self) -> bool:
        return self.error is None and self.text is not None


class StreamAttempt:
    def __init__(self, model_name: str) -> None:
        self.model_name = model_name
        self.queue: asyncio.Queue[Optional[str]] = asyncio.Queue()
        self.first_ready = asyncio.Event()
        self.has_text: bool = False
        self.failed: bool = False
        self.discarded: bool = False
        self.error: Optional[Exception] = None
        self.finish_reason: Optional[str] = None
        self.full_text: str = ""
        self.cost_usd: float = 0.0
        self.task: Optional[asyncio.Task[None]] = None


class AnswerService:
    def __init__(
        self,
        settings: Settings,
        client: Optional[Any] = None,
    ) -> None:
        self.settings = settings
        self._client = client
        self._owns_client = client is None
        self.cache = AnswerCache(settings.cache_seconds)
        self.stats = CostStats()
        self.logger = RequestLogger(settings.log_file)
        self.background_tasks: set[asyncio.Task[Any]] = set()

    def get_client(self) -> Any:
        if self._client is None:
            self._client = genai.Client()
        return self._client

    def _spawn_detached(self, coro: Any) -> asyncio.Task[Any]:
        task = asyncio.create_task(coro)
        self.background_tasks.add(task)
        task.add_done_callback(self.background_tasks.discard)
        return task

    async def shutdown(self) -> None:
        if self.background_tasks:
            tasks = list(self.background_tasks)
            await asyncio.wait(tasks, timeout=30.0)
        if self._owns_client and self._client is not None:
            aio = getattr(self._client, "aio", None)
            aclose = getattr(aio, "aclose", None)
            if callable(aclose):
                await aclose()

    def _start_non_stream_call(
        self,
        model_cfg: ModelConfig,
        question: str,
        tracker: RequestTracker,
    ) -> asyncio.Task[NonStreamResult]:
        tracker.register_call()

        async def _run() -> NonStreamResult:
            cost = 0.0
            text: Optional[str] = None
            finish_reason: Optional[str] = None
            err: Optional[Exception] = None
            try:
                client = self.get_client()
                response = await client.aio.models.generate_content(
                    model=model_cfg.name,
                    contents=question,
                )
                usage = getattr(response, "usage_metadata", None)
                cost = compute_cost_usd(usage, model_cfg.price_in, model_cfg.price_out)
                finish_reason = extract_finish_reason(response)
                if not is_prompt_blocked(response):
                    text = response.text
                if text is not None and is_complete_finish_reason(finish_reason):
                    self.cache.set(question, text)
            except Exception as exc:
                err = exc
            finally:
                self.stats.add(cost)
                tracker.record_call_finished(cost)
            return NonStreamResult(
                model_name=model_cfg.name,
                text=text,
                finish_reason=finish_reason,
                cost_usd=cost,
                error=err,
            )

        return self._spawn_detached(_run())

    def _start_stream_call(
        self,
        model_cfg: ModelConfig,
        question: str,
        tracker: RequestTracker,
    ) -> StreamAttempt:
        tracker.register_call()
        attempt = StreamAttempt(model_cfg.name)

        async def _run() -> None:
            chunks_text: list[str] = []
            last_usage: Any = None
            last_finish_reason: Optional[str] = None
            stream_errored = False
            blocked = False
            try:
                client = self.get_client()
                stream = await client.aio.models.generate_content_stream(
                    model=model_cfg.name,
                    contents=question,
                )
                async for chunk in stream:
                    usage = getattr(chunk, "usage_metadata", None)
                    if usage is not None:
                        last_usage = usage
                    if is_prompt_blocked(chunk):
                        blocked = True
                    fr = extract_finish_reason(chunk)
                    if fr is not None:
                        last_finish_reason = fr
                    text = chunk.text
                    if text:
                        chunks_text.append(text)
                        if not attempt.discarded:
                            await attempt.queue.put(text)
                        if not attempt.has_text:
                            attempt.has_text = True
                            attempt.first_ready.set()
            except Exception as exc:
                stream_errored = True
                attempt.error = exc
            finally:
                cost = compute_cost_usd(
                    last_usage, model_cfg.price_in, model_cfg.price_out
                )
                attempt.cost_usd = cost
                self.stats.add(cost)
                attempt.full_text = "".join(chunks_text)
                attempt.finish_reason = last_finish_reason
                if not attempt.has_text or (blocked and not chunks_text):
                    attempt.failed = True
                elif not stream_errored and is_complete_finish_reason(
                    last_finish_reason
                ):
                    self.cache.set(question, attempt.full_text)
                tracker.record_call_finished(cost)
                attempt.first_ready.set()
                if not attempt.discarded:
                    await attempt.queue.put(None)

        attempt.task = self._spawn_detached(_run())
        return attempt

    async def ask_non_stream(
        self, question: str, request: Request
    ) -> dict[str, str]:
        tracker = RequestTracker(self.logger, question=question, stream=False)
        cached = self.cache.get(question)
        if cached is not None:
            tracker.set_outcome(cached=True)
            tracker.seal()
            return {"answer": cached}

        try:
            task1 = self._start_non_stream_call(
                self.settings.first_model, question, tracker
            )
            done, _ = await asyncio.wait(
                {task1}, timeout=self.settings.hedge_delay_seconds
            )
            if done:
                res1 = task1.result()
                if res1.ok:
                    tracker.set_outcome(model=res1.model_name)
                    return {"answer": res1.text}  # type: ignore[dict-item]
                # First model failed/blocked; try second model immediately.
                if await request.is_disconnected():
                    raise HTTPException(status_code=499, detail="Client disconnected")
                task2 = self._start_non_stream_call(
                    self.settings.second_model, question, tracker
                )
                res2 = await asyncio.shield(task2)
                if res2.ok:
                    tracker.set_outcome(model=res2.model_name)
                    return {"answer": res2.text}  # type: ignore[dict-item]
                raise HTTPException(
                    status_code=502, detail="Both models failed to answer"
                )

            # First model hasn't finished within hedge_delay_seconds.
            if await request.is_disconnected():
                raise HTTPException(status_code=499, detail="Client disconnected")
            task2 = self._start_non_stream_call(
                self.settings.second_model, question, tracker
            )
            pending: set[asyncio.Task[NonStreamResult]] = {task1, task2}
            while pending:
                finished, pending = await asyncio.wait(
                    pending, return_when=asyncio.FIRST_COMPLETED
                )
                for t in finished:
                    res = t.result()
                    if res.ok:
                        tracker.set_outcome(model=res.model_name)
                        # Leave any remaining task running so its cost is accounted for.
                        return {"answer": res.text}  # type: ignore[dict-item]

            raise HTTPException(
                status_code=502, detail="Both models failed to answer"
            )
        finally:
            tracker.seal()

    async def ask_stream(
        self, question: str, request: Request
    ) -> StreamingResponse:
        tracker = RequestTracker(self.logger, question=question, stream=True)
        cached = self.cache.get(question)
        if cached is not None:
            tracker.set_outcome(cached=True)
            tracker.seal()

            async def _cached_gen() -> AsyncIterator[str]:
                if cached:
                    yield f"data: {json.dumps({'text': cached})}\n\n"
                yield "data: [DONE]\n\n"

            return StreamingResponse(
                _cached_gen(),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
            )

        winner: Optional[StreamAttempt] = None
        loser: Optional[StreamAttempt] = None
        try:
            attempt1 = self._start_stream_call(
                self.settings.first_model, question, tracker
            )
            wait1 = asyncio.create_task(attempt1.first_ready.wait())
            try:
                done, _ = await asyncio.wait(
                    {wait1}, timeout=self.settings.hedge_delay_seconds
                )
            finally:
                if not wait1.done():
                    wait1.cancel()

            if done:
                if attempt1.has_text:
                    winner = attempt1
                else:
                    # First model failed or blocked before any text.
                    if await request.is_disconnected():
                        raise HTTPException(
                            status_code=499, detail="Client disconnected"
                        )
                    attempt2 = self._start_stream_call(
                        self.settings.second_model, question, tracker
                    )
                    await attempt2.first_ready.wait()
                    if attempt2.has_text:
                        winner = attempt2
                    else:
                        raise HTTPException(
                            status_code=502, detail="Both models failed to answer"
                        )
            else:
                # Hedge after timeout: keep attempt1 running and start attempt2.
                if await request.is_disconnected():
                    attempt1.discarded = True
                    raise HTTPException(status_code=499, detail="Client disconnected")
                attempt2 = self._start_stream_call(
                    self.settings.second_model, question, tracker
                )
                wait_map = {
                    asyncio.create_task(attempt1.first_ready.wait()): attempt1,
                    asyncio.create_task(attempt2.first_ready.wait()): attempt2,
                }
                pending_waits = set(wait_map.keys())
                try:
                    while pending_waits and winner is None:
                        finished, pending_waits = await asyncio.wait(
                            pending_waits, return_when=asyncio.FIRST_COMPLETED
                        )
                        for w in finished:
                            cand = wait_map[w]
                            if cand.has_text:
                                winner = cand
                                loser = attempt2 if cand is attempt1 else attempt1
                                break
                finally:
                    for w in pending_waits:
                        w.cancel()

                if winner is None:
                    raise HTTPException(
                        status_code=502, detail="Both models failed to answer"
                    )

            if loser is not None:
                loser.discarded = True
            tracker.set_outcome(model=winner.model_name)
        finally:
            tracker.seal()

        async def _event_stream() -> AsyncIterator[str]:
            assert winner is not None
            try:
                while True:
                    piece = await winner.queue.get()
                    if piece is None:
                        break
                    yield f"data: {json.dumps({'text': piece})}\n\n"
                yield "data: [DONE]\n\n"
            except (asyncio.CancelledError, GeneratorExit):
                winner.discarded = True
                raise

        return StreamingResponse(
            _event_stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )


class AskRequest(BaseModel):
    question: str
    stream: bool = False


def create_app(
    settings: Optional[Settings] = None,
    client: Optional[Any] = None,
) -> FastAPI:
    resolved_settings = settings or Settings.from_env()
    service = AnswerService(settings=resolved_settings, client=client)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        await service.shutdown()

    application = FastAPI(lifespan=lifespan)
    application.state.service = service

    @application.post("/ask")
    async def ask(body: AskRequest, request: Request) -> Any:
        if body.stream:
            return await service.ask_stream(body.question, request)
        return await service.ask_non_stream(body.question, request)

    @application.get("/stats")
    async def stats() -> dict[str, float]:
        return {"total_cost_usd": service.stats.total_cost_usd}

    return application


app = create_app()
