from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import threading
import time
from typing import Any, AsyncIterator, Callable, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from google import genai
from pydantic import BaseModel
from starlette.types import Receive, Scope, Send


@dataclass
class Settings:
    first_model: str
    second_model: str
    first_price_in: float
    first_price_out: float
    second_price_in: float
    second_price_out: float
    cache_seconds: float = 3600.0
    log_file: str = ""
    hedge_delay_seconds: float = 2.0

    @classmethod
    def from_env(cls) -> "Settings":
        def _float_env(name: str, default: float) -> float:
            raw = os.environ.get(name, "").strip()
            return float(raw) if raw else default

        return cls(
            first_model=os.environ.get("FIRST_MODEL", "").strip(),
            second_model=os.environ.get("SECOND_MODEL", "").strip(),
            first_price_in=_float_env("FIRST_PRICE_IN", 0.0),
            first_price_out=_float_env("FIRST_PRICE_OUT", 0.0),
            second_price_in=_float_env("SECOND_PRICE_IN", 0.0),
            second_price_out=_float_env("SECOND_PRICE_OUT", 0.0),
            cache_seconds=_float_env("CACHE_SECONDS", 3600.0),
            log_file=os.environ.get("LOG_FILE", "").strip(),
            hedge_delay_seconds=2.0,
        )


class AskRequest(BaseModel):
    question: str
    stream: bool = False


@dataclass
class CacheEntry:
    answer: str
    expires_at: float


class AnswerCache:
    def __init__(
        self,
        ttl_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl = ttl_seconds
        self._clock = clock
        self._entries: dict[str, CacheEntry] = {}

    def get(self, question: str) -> Optional[str]:
        entry = self._entries.get(question)
        if entry is None:
            return None
        if self._clock() >= entry.expires_at:
            self._entries.pop(question, None)
            return None
        return entry.answer

    def set(self, question: str, answer: str) -> None:
        if self._ttl <= 0:
            return
        self._entries[question] = CacheEntry(
            answer=answer,
            expires_at=self._clock() + self._ttl,
        )


class StatsTracker:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._total_cost_usd: float = 0.0

    def add_cost(self, cost_usd: float) -> None:
        if cost_usd <= 0.0:
            return
        with self._lock:
            self._total_cost_usd += cost_usd

    @property
    def total_cost_usd(self) -> float:
        with self._lock:
            return self._total_cost_usd


class RequestLogger:
    def __init__(self, log_file: str) -> None:
        self._log_file = log_file
        self._lock = threading.Lock()

    def write(self, record: dict[str, Any]) -> None:
        if not self._log_file:
            return
        path = Path(self._log_file)
        line = json.dumps(record, ensure_ascii=False) + "\n"
        with self._lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as fh:
                fh.write(line)
                fh.flush()


def _is_prompt_blocked(response: Any) -> bool:
    pf = getattr(response, "prompt_feedback", None)
    if pf is None:
        return False
    reason = getattr(pf, "block_reason", None)
    if reason is None:
        return False
    name = getattr(reason, "name", str(reason))
    return name not in ("", "NONE", "BLOCKED_REASON_UNSPECIFIED")


def _get_finish_reason(response: Any) -> Optional[str]:
    candidates = getattr(response, "candidates", None)
    if not candidates:
        return None
    reason = getattr(candidates[0], "finish_reason", None)
    if reason is None:
        return None
    name = getattr(reason, "name", str(reason))
    if name in ("", "FINISH_REASON_UNSPECIFIED"):
        return None
    return name


def _is_cacheable_finish_reason(finish_reason: Optional[str]) -> bool:
    return finish_reason == "STOP"


def _extract_text(response: Any) -> Optional[str]:
    try:
        return getattr(response, "text", None)
    except Exception:
        return None


def _compute_cost(usage_metadata: Any, price_in: float, price_out: float) -> float:
    if usage_metadata is None:
        return 0.0
    prompt_tokens = getattr(usage_metadata, "prompt_token_count", None) or 0
    cand_tokens = getattr(usage_metadata, "candidates_token_count", None) or 0
    thoughts_tokens = getattr(usage_metadata, "thoughts_token_count", None) or 0
    output_tokens = cand_tokens + thoughts_tokens
    return (prompt_tokens * price_in + output_tokens * price_out) / 1_000_000.0


@dataclass
class ModelCallResult:
    model: str
    ok: bool
    text: Optional[str] = None
    finish_reason: Optional[str] = None
    cacheable: bool = False
    cost_usd: float = 0.0
    error: Optional[str] = None


@dataclass
class StreamCall:
    model: str
    price_in: float
    price_out: float
    queue: asyncio.Queue[Optional[str]] = field(default_factory=asyncio.Queue)
    ready: asyncio.Event = field(default_factory=asyncio.Event)
    finished: asyncio.Event = field(default_factory=asyncio.Event)
    chunks: list[str] = field(default_factory=list)
    has_first_chunk: bool = False
    finish_reason: Optional[str] = None
    blocked: bool = False
    error: Optional[str] = None
    cost_usd: float = 0.0
    done: bool = False
    abandoned: bool = False


class RequestTracker:
    def __init__(
        self,
        service: "AnswerService",
        question: str,
        stream: bool,
        cached: bool = False,
    ) -> None:
        self.service = service
        self.question = question
        self.stream = stream
        self.cached = cached
        self.winner_model: Optional[str] = None
        self.non_stream_tasks: list[asyncio.Task[ModelCallResult]] = []
        self.stream_calls: list[StreamCall] = []
        self.stream_tasks: list[asyncio.Task[None]] = []
        self._finalized = False

    def add_non_stream_task(self, task: asyncio.Task[ModelCallResult]) -> None:
        self.non_stream_tasks.append(task)

    def add_stream_call(self, call: StreamCall, task: asyncio.Task[None]) -> None:
        self.stream_calls.append(call)
        self.stream_tasks.append(task)

    def abandon_all_streams(self) -> None:
        for call in self.stream_calls:
            call.abandoned = True

    def all_calls_done(self) -> bool:
        return all(t.done() for t in self.non_stream_tasks) and all(
            c.finished.is_set() for c in self.stream_calls
        )

    def _compute_total_cost(self) -> float:
        total = 0.0
        for task in self.non_stream_tasks:
            if task.done() and not task.cancelled():
                try:
                    total += task.result().cost_usd
                except Exception:
                    pass
        for call in self.stream_calls:
            total += call.cost_usd
        return total

    def _write_log(self) -> None:
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "question": self.question,
            "stream": self.stream,
            "cached": self.cached,
            "model": self.winner_model,
            "cost_usd": self._compute_total_cost(),
        }
        self.service.logger.write(record)

    def finalize_now_if_ready(self) -> bool:
        if self._finalized:
            return True
        if self.all_calls_done():
            self._finalized = True
            self._write_log()
            return True
        return False

    def schedule_finalize(self) -> None:
        if self._finalized:
            return
        if self.all_calls_done():
            self._finalized = True
            self._write_log()
            return
        self._finalized = True

        async def _wait_and_log() -> None:
            pending: list[asyncio.Task[Any]] = [
                *self.non_stream_tasks,
                *self.stream_tasks,
            ]
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
            self._write_log()

        self.service.track_background_task(asyncio.create_task(_wait_and_log()))


class TrackedStreamingResponse(StreamingResponse):
    def __init__(
        self,
        *args: Any,
        on_complete: Callable[[], None],
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self._on_complete = on_complete

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._on_complete()


class AnswerService:
    def __init__(
        self,
        settings: Settings,
        client: Any = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.settings = settings
        self._client = client
        self.cache = AnswerCache(ttl_seconds=settings.cache_seconds, clock=clock)
        self.stats = StatsTracker()
        self.logger = RequestLogger(settings.log_file)
        self.background_tasks: set[asyncio.Task[Any]] = set()

    def _get_client(self) -> Any:
        if self._client is None:
            self._client = genai.Client()
        return self._client

    def track_background_task(self, task: asyncio.Task[Any]) -> asyncio.Task[Any]:
        self.background_tasks.add(task)
        task.add_done_callback(self.background_tasks.discard)
        return task

    async def _run_non_stream_call(
        self,
        model: str,
        price_in: float,
        price_out: float,
        question: str,
    ) -> ModelCallResult:
        cost = 0.0
        try:
            response = await self._get_client().aio.models.generate_content(
                model=model,
                contents=question,
            )
            usage = getattr(response, "usage_metadata", None)
            cost = _compute_cost(usage, price_in, price_out)
            self.stats.add_cost(cost)

            if _is_prompt_blocked(response):
                return ModelCallResult(
                    model=model,
                    ok=False,
                    cost_usd=cost,
                    error="prompt_blocked",
                )

            text = _extract_text(response)
            if not text:
                return ModelCallResult(
                    model=model,
                    ok=False,
                    cost_usd=cost,
                    error="empty_response",
                )

            finish_reason = _get_finish_reason(response)
            return ModelCallResult(
                model=model,
                ok=True,
                text=text,
                finish_reason=finish_reason,
                cacheable=_is_cacheable_finish_reason(finish_reason),
                cost_usd=cost,
            )
        except Exception as exc:
            return ModelCallResult(
                model=model,
                ok=False,
                cost_usd=cost,
                error=str(exc),
            )

    def _spawn_non_stream(
        self,
        tracker: RequestTracker,
        model: str,
        price_in: float,
        price_out: float,
        question: str,
    ) -> asyncio.Task[ModelCallResult]:
        task = self.track_background_task(
            asyncio.create_task(
                self._run_non_stream_call(model, price_in, price_out, question)
            )
        )
        tracker.add_non_stream_task(task)
        return task

    async def _run_stream_producer(self, call: StreamCall, question: str) -> None:
        last_usage = None
        try:
            stream = await self._get_client().aio.models.generate_content_stream(
                model=call.model,
                contents=question,
            )
            async for chunk in stream:
                usage = getattr(chunk, "usage_metadata", None)
                if usage is not None:
                    last_usage = usage

                if _is_prompt_blocked(chunk):
                    call.blocked = True
                    continue

                fr = _get_finish_reason(chunk)
                if fr is not None:
                    call.finish_reason = fr

                text = _extract_text(chunk)
                if text:
                    call.chunks.append(text)
                    if not call.abandoned:
                        await call.queue.put(text)
                    if not call.has_first_chunk:
                        call.has_first_chunk = True
                        call.ready.set()
        except Exception as exc:
            call.error = str(exc)
        finally:
            cost = _compute_cost(last_usage, call.price_in, call.price_out)
            call.cost_usd = cost
            self.stats.add_cost(cost)
            if not call.has_first_chunk and not call.error:
                call.blocked = True
            call.done = True
            call.ready.set()
            if not call.abandoned:
                await call.queue.put(None)
            call.finished.set()

    def _spawn_stream(
        self,
        tracker: RequestTracker,
        model: str,
        price_in: float,
        price_out: float,
        question: str,
    ) -> StreamCall:
        call = StreamCall(model=model, price_in=price_in, price_out=price_out)
        task = self.track_background_task(
            asyncio.create_task(self._run_stream_producer(call, question))
        )
        tracker.add_stream_call(call, task)
        return call

    async def ask_non_stream(self, question: str) -> dict[str, str]:
        cached_answer = self.cache.get(question)
        if cached_answer is not None:
            tracker = RequestTracker(self, question=question, stream=False, cached=True)
            tracker.finalize_now_if_ready()
            return {"answer": cached_answer}

        tracker = RequestTracker(self, question=question, stream=False, cached=False)
        try:
            t1 = self._spawn_non_stream(
                tracker,
                self.settings.first_model,
                self.settings.first_price_in,
                self.settings.first_price_out,
                question,
            )

            done, _ = await asyncio.wait(
                {t1}, timeout=self.settings.hedge_delay_seconds
            )

            winner: Optional[ModelCallResult] = None
            if t1 in done:
                r1 = t1.result()
                if r1.ok:
                    winner = r1
                elif self.settings.second_model:
                    t2 = self._spawn_non_stream(
                        tracker,
                        self.settings.second_model,
                        self.settings.second_price_in,
                        self.settings.second_price_out,
                        question,
                    )
                    await asyncio.wait({t2})
                    r2 = t2.result()
                    if r2.ok:
                        winner = r2
            else:
                pending: set[asyncio.Task[ModelCallResult]] = {t1}
                if self.settings.second_model:
                    t2 = self._spawn_non_stream(
                        tracker,
                        self.settings.second_model,
                        self.settings.second_price_in,
                        self.settings.second_price_out,
                        question,
                    )
                    pending.add(t2)

                while pending:
                    finished_batch, pending = await asyncio.wait(
                        pending, return_when=asyncio.FIRST_COMPLETED
                    )
                    for task in finished_batch:
                        res = task.result()
                        if res.ok and winner is None:
                            winner = res
                    if winner is not None:
                        break

            if winner is None or winner.text is None:
                tracker.schedule_finalize()
                raise HTTPException(status_code=502, detail="All models failed")

            tracker.winner_model = winner.model
            if winner.cacheable:
                self.cache.set(question, winner.text)

            tracker.schedule_finalize()
            return {"answer": winner.text}
        except HTTPException:
            raise
        except BaseException:
            tracker.schedule_finalize()
            raise

    def ask_stream(self, question: str) -> StreamingResponse:
        cached_answer = self.cache.get(question)
        if cached_answer is not None:
            tracker = RequestTracker(self, question=question, stream=True, cached=True)

            async def _cached_gen() -> AsyncIterator[str]:
                yield f"data: {json.dumps({'text': cached_answer})}\n\n"
                yield "data: [DONE]\n\n"

            return TrackedStreamingResponse(
                _cached_gen(),
                media_type="text/event-stream",
                headers={
                    "Cache-Control": "no-cache",
                    "X-Accel-Buffering": "no",
                },
                on_complete=tracker.schedule_finalize,
            )

        tracker = RequestTracker(self, question=question, stream=True, cached=False)
        call1 = self._spawn_stream(
            tracker,
            self.settings.first_model,
            self.settings.first_price_in,
            self.settings.first_price_out,
            question,
        )

        async def _stream_gen() -> AsyncIterator[str]:
            waiters: list[asyncio.Task[Any]] = []
            try:
                w1 = asyncio.create_task(call1.ready.wait())
                waiters.append(w1)
                done, _ = await asyncio.wait(
                    {w1}, timeout=self.settings.hedge_delay_seconds
                )

                winner: Optional[StreamCall] = None
                if w1 in done:
                    if call1.has_first_chunk:
                        winner = call1
                    elif self.settings.second_model:
                        call2 = self._spawn_stream(
                            tracker,
                            self.settings.second_model,
                            self.settings.second_price_in,
                            self.settings.second_price_out,
                            question,
                        )
                        w2 = asyncio.create_task(call2.ready.wait())
                        waiters.append(w2)
                        await asyncio.wait({w2})
                        if call2.has_first_chunk:
                            winner = call2
                else:
                    task_to_call: dict[asyncio.Task[Any], StreamCall] = {w1: call1}
                    if self.settings.second_model:
                        call2 = self._spawn_stream(
                            tracker,
                            self.settings.second_model,
                            self.settings.second_price_in,
                            self.settings.second_price_out,
                            question,
                        )
                        w2 = asyncio.create_task(call2.ready.wait())
                        waiters.append(w2)
                        task_to_call[w2] = call2

                    pending_waiters: set[asyncio.Task[Any]] = set(task_to_call.keys())
                    while pending_waiters:
                        finished_batch, pending_waiters = await asyncio.wait(
                            pending_waiters, return_when=asyncio.FIRST_COMPLETED
                        )
                        for wt in finished_batch:
                            candidate = task_to_call[wt]
                            if candidate.has_first_chunk and winner is None:
                                winner = candidate
                        if winner is not None:
                            for other_call in task_to_call.values():
                                if other_call is not winner:
                                    other_call.abandoned = True
                            break

                if winner is None:
                    yield "data: [DONE]\n\n"
                    return

                tracker.winner_model = winner.model
                while True:
                    piece = await winner.queue.get()
                    if piece is None:
                        break
                    yield f"data: {json.dumps({'text': piece})}\n\n"

                await winner.finished.wait()
                if (
                    winner.error is None
                    and not winner.blocked
                    and _is_cacheable_finish_reason(winner.finish_reason)
                ):
                    self.cache.set(question, "".join(winner.chunks))

                yield "data: [DONE]\n\n"
            finally:
                for wt in waiters:
                    if not wt.done():
                        wt.cancel()
                tracker.abandon_all_streams()
                tracker.finalize_now_if_ready()

        def _on_complete() -> None:
            tracker.abandon_all_streams()
            tracker.schedule_finalize()

        return TrackedStreamingResponse(
            _stream_gen(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
            on_complete=_on_complete,
        )


def create_app(
    settings: Optional[Settings] = None,
    client: Any = None,
    clock: Callable[[], float] = time.monotonic,
) -> FastAPI:
    resolved_settings = settings or Settings.from_env()
    service = AnswerService(settings=resolved_settings, client=client, clock=clock)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        tasks = list(service.background_tasks)
        if tasks:
            await asyncio.wait(tasks, timeout=5.0)
        if service._client is not None and client is None:
            aio = getattr(service._client, "aio", None)
            aclose = getattr(aio, "aclose", None)
            if callable(aclose):
                try:
                    await aclose()
                except Exception:
                    pass

    app = FastAPI(lifespan=lifespan)
    app.state.service = service

    @app.post("/ask")
    async def ask(req: AskRequest):
        if req.stream:
            return service.ask_stream(req.question)
        return await service.ask_non_stream(req.question)

    @app.get("/stats")
    async def stats():
        return {"total_cost_usd": service.stats.total_cost_usd}

    return app


app = create_app()
