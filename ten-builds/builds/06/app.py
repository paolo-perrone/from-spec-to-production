from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from google import genai
from google.genai import types
from pydantic import BaseModel

_COMPLETE_FINISH_REASONS = {
    None,
    types.FinishReason.STOP,
    types.FinishReason.FINISH_REASON_UNSPECIFIED,
    "STOP",
    "FINISH_REASON_UNSPECIFIED",
}


class ModelFailedError(Exception):
    """Raised when a model call fails, is blocked, or produces no answer."""


class AskRequest(BaseModel):
    question: str
    stream: bool = False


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

    @classmethod
    def from_env(cls) -> Settings:
        cache_raw = os.environ.get("CACHE_SECONDS")
        cache_seconds = float(cache_raw) if cache_raw not in (None, "") else 3600.0
        return cls(
            first_model=os.environ.get("FIRST_MODEL", ""),
            second_model=os.environ.get("SECOND_MODEL", ""),
            first_price_in=float(os.environ.get("FIRST_PRICE_IN") or 0.0),
            first_price_out=float(os.environ.get("FIRST_PRICE_OUT") or 0.0),
            second_price_in=float(os.environ.get("SECOND_PRICE_IN") or 0.0),
            second_price_out=float(os.environ.get("SECOND_PRICE_OUT") or 0.0),
            cache_seconds=cache_seconds,
            log_file=os.environ.get("LOG_FILE", ""),
        )


@dataclass(frozen=True)
class CacheEntry:
    answer: str
    expires_at: float


def _is_blocked(response: Any) -> bool:
    prompt_feedback = getattr(response, "prompt_feedback", None)
    if prompt_feedback is None:
        return False
    block_reason = getattr(prompt_feedback, "block_reason", None)
    if block_reason is None:
        return False
    return str(block_reason) not in ("", "BLOCK_REASON_UNSPECIFIED", "BlockedReason.BLOCK_REASON_UNSPECIFIED")


def _is_complete_finish_reason(finish_reason: Any) -> bool:
    return finish_reason in _COMPLETE_FINISH_REASONS


def compute_cost(usage: Any, price_in: float, price_out: float) -> float:
    if usage is None:
        return 0.0
    in_tokens = getattr(usage, "prompt_token_count", None) or 0
    out_tokens = getattr(usage, "candidates_token_count", None) or 0
    return (in_tokens * price_in + out_tokens * price_out) / 1_000_000.0


@dataclass
class ModelCallResult:
    text: str
    is_complete: bool
    cost_usd: float


@dataclass
class StreamRunner:
    model: str
    price_in: float
    price_out: float
    queue: asyncio.Queue[tuple[str, Any]] = field(default_factory=asyncio.Queue)
    first_text_event: asyncio.Event = field(default_factory=asyncio.Event)
    failed_event: asyncio.Event = field(default_factory=asyncio.Event)
    cost_usd: float = 0.0
    cost_recorded: bool = False
    task: asyncio.Task[None] | None = None


class ServiceState:
    def __init__(self, client: Any = None, hedge_delay: float = 2.0) -> None:
        self._client = client
        self.hedge_delay = hedge_delay
        self._cache: dict[str, CacheEntry] = {}
        self._cost_lock = threading.Lock()
        self._log_lock = threading.Lock()
        self.total_cost_usd: float = 0.0
        self.background_tasks: set[asyncio.Task[Any]] = set()

    def get_client(self) -> Any:
        if self._client is None:
            self._client = genai.Client()
        return self._client

    def get_cached(self, question: str) -> str | None:
        entry = self._cache.get(question)
        if entry is None:
            return None
        if time.monotonic() >= entry.expires_at:
            return None
        return entry.answer

    def set_cached(self, question: str, answer: str, cache_seconds: float) -> None:
        if cache_seconds <= 0:
            return
        self._cache[question] = CacheEntry(
            answer=answer,
            expires_at=time.monotonic() + cache_seconds,
        )

    def add_cost(self, cost_usd: float) -> None:
        if cost_usd == 0.0:
            return
        with self._cost_lock:
            self.total_cost_usd += cost_usd

    def track_task(self, task: asyncio.Task[Any]) -> asyncio.Task[Any]:
        self.background_tasks.add(task)
        task.add_done_callback(self.background_tasks.discard)
        return task

    def write_log(self, settings: Settings, record: dict[str, Any]) -> None:
        if not settings.log_file:
            return
        line = json.dumps(record) + "\n"
        path = Path(settings.log_file)
        with self._log_lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write(line)
                f.flush()


async def _wait_event(event: asyncio.Event) -> None:
    await event.wait()


async def _run_generate(
    state: ServiceState,
    model: str,
    question: str,
    price_in: float,
    price_out: float,
    cost_holder: list[float],
) -> ModelCallResult:
    client = state.get_client()
    response = await client.aio.models.generate_content(
        model=model,
        contents=question,
    )
    usage = getattr(response, "usage_metadata", None)
    cost = compute_cost(usage, price_in, price_out)
    cost_holder[0] = cost
    state.add_cost(cost)

    if _is_blocked(response):
        raise ModelFailedError(f"Model {model} blocked the prompt")

    candidates = getattr(response, "candidates", None)
    if not candidates:
        raise ModelFailedError(f"Model {model} returned no candidates")

    text = getattr(response, "text", None)
    if text is None:
        raise ModelFailedError(f"Model {model} returned no text")

    finish_reason = getattr(candidates[0], "finish_reason", None)
    is_complete = _is_complete_finish_reason(finish_reason)
    return ModelCallResult(text=text, is_complete=is_complete, cost_usd=cost)


async def _run_stream(
    state: ServiceState,
    runner: StreamRunner,
    question: str,
) -> None:
    client = state.get_client()
    latest_usage: Any = None
    last_finish_reason: Any = None
    collected: list[str] = []

    def record_cost() -> None:
        if not runner.cost_recorded:
            cost = compute_cost(latest_usage, runner.price_in, runner.price_out)
            runner.cost_usd = cost
            runner.cost_recorded = True
            state.add_cost(cost)

    try:
        stream = await client.aio.models.generate_content_stream(
            model=runner.model,
            contents=question,
        )
        async for chunk in stream:
            usage = getattr(chunk, "usage_metadata", None)
            if usage is not None:
                latest_usage = usage

            if _is_blocked(chunk):
                raise ModelFailedError(f"Model {runner.model} blocked the prompt")

            candidates = getattr(chunk, "candidates", None)
            if candidates:
                fr = getattr(candidates[0], "finish_reason", None)
                if fr is not None:
                    last_finish_reason = fr

            chunk_text = getattr(chunk, "text", None)
            if chunk_text:
                collected.append(chunk_text)
                await runner.queue.put(("chunk", chunk_text))
                runner.first_text_event.set()

        if not collected:
            raise ModelFailedError(f"Model {runner.model} returned no text")

        record_cost()
        is_complete = _is_complete_finish_reason(last_finish_reason)
        await runner.queue.put(("done", ("".join(collected), is_complete)))
        runner.first_text_event.set()
    except Exception as exc:
        record_cost()
        await runner.queue.put(("error", exc))
        runner.failed_event.set()
    finally:
        record_cost()


async def _finalize_non_streaming_log(
    state: ServiceState,
    settings: Settings,
    question: str,
    tasks: list[asyncio.Task[ModelCallResult]],
    cost_holders: list[list[float]],
) -> None:
    await asyncio.gather(*tasks, return_exceptions=True)
    total = sum(h[0] for h in cost_holders)
    state.write_log(
        settings,
        {
            "question": question,
            "cost_usd": total,
            "cached": False,
            "stream": False,
        },
    )


async def _finalize_streaming_log(
    state: ServiceState,
    settings: Settings,
    question: str,
    runners: list[StreamRunner],
) -> None:
    tasks = [r.task for r in runners if r.task is not None]
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
    total = sum(r.cost_usd for r in runners)
    state.write_log(
        settings,
        {
            "question": question,
            "cost_usd": total,
            "cached": False,
            "stream": True,
        },
    )


async def _handle_non_streaming(
    state: ServiceState,
    settings: Settings,
    question: str,
) -> dict[str, str]:
    cached = state.get_cached(question)
    if cached is not None:
        state.write_log(
            settings,
            {
                "question": question,
                "cost_usd": 0.0,
                "cached": True,
                "stream": False,
            },
        )
        return {"answer": cached}

    tasks: list[asyncio.Task[ModelCallResult]] = []
    cost_holders: list[list[float]] = []
    logged = False

    def start_model(model: str, price_in: float, price_out: float) -> asyncio.Task[ModelCallResult]:
        holder = [0.0]
        cost_holders.append(holder)
        task = state.track_task(
            asyncio.create_task(
                _run_generate(state, model, question, price_in, price_out, holder)
            )
        )
        tasks.append(task)
        return task

    try:
        t1 = start_model(settings.first_model, settings.first_price_in, settings.first_price_out)
        done, _ = await asyncio.wait({t1}, timeout=state.hedge_delay, return_when=asyncio.FIRST_COMPLETED)

        if t1 in done:
            try:
                res = t1.result()
                if res.is_complete:
                    state.set_cached(question, res.text, settings.cache_seconds)
                state.write_log(
                    settings,
                    {
                        "question": question,
                        "cost_usd": sum(h[0] for h in cost_holders),
                        "cached": False,
                        "stream": False,
                        "model": settings.first_model,
                    },
                )
                logged = True
                return {"answer": res.text}
            except Exception:
                pass

        if not settings.second_model:
            if t1 in done:
                raise HTTPException(status_code=502, detail="First model failed and no second model configured")
            res = await t1
            if res.is_complete:
                state.set_cached(question, res.text, settings.cache_seconds)
            state.write_log(
                settings,
                {
                    "question": question,
                    "cost_usd": sum(h[0] for h in cost_holders),
                    "cached": False,
                    "stream": False,
                    "model": settings.first_model,
                },
            )
            logged = True
            return {"answer": res.text}

        t2 = start_model(settings.second_model, settings.second_price_in, settings.second_price_out)
        pending: set[asyncio.Task[ModelCallResult]] = {t for t in (t1, t2) if not t.done()}
        if not pending:
            pending = {t2}

        # Check if t1 already succeeded right as timeout hit
        if t1.done() and not t1.cancelled() and t1.exception() is None:
            res = t1.result()
            if res.is_complete:
                state.set_cached(question, res.text, settings.cache_seconds)
            state.write_log(
                settings,
                {
                    "question": question,
                    "cost_usd": sum(h[0] for h in cost_holders),
                    "cached": False,
                    "stream": False,
                    "model": settings.first_model,
                },
            )
            logged = True
            return {"answer": res.text}

        while pending:
            done_set, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
            for t in done_set:
                try:
                    res = t.result()
                except Exception:
                    continue
                winning_model = settings.first_model if t is t1 else settings.second_model
                if res.is_complete:
                    state.set_cached(question, res.text, settings.cache_seconds)
                state.write_log(
                    settings,
                    {
                        "question": question,
                        "cost_usd": sum(h[0] for h in cost_holders),
                        "cached": False,
                        "stream": False,
                        "model": winning_model,
                    },
                )
                logged = True
                return {"answer": res.text}

        raise HTTPException(status_code=502, detail="Both models failed")
    except HTTPException:
        if not logged:
            state.write_log(
                settings,
                {
                    "question": question,
                    "cost_usd": sum(h[0] for h in cost_holders),
                    "cached": False,
                    "stream": False,
                    "error": True,
                },
            )
            logged = True
        raise
    except asyncio.CancelledError:
        if not logged and tasks:
            state.track_task(
                asyncio.create_task(
                    _finalize_non_streaming_log(state, settings, question, tasks, cost_holders)
                )
            )
            logged = True
        raise
    except Exception as exc:
        if not logged:
            state.write_log(
                settings,
                {
                    "question": question,
                    "cost_usd": sum(h[0] for h in cost_holders),
                    "cached": False,
                    "stream": False,
                    "error": True,
                },
            )
            logged = True
        raise HTTPException(status_code=502, detail=str(exc)) from exc


async def _pick_stream_winner(
    state: ServiceState,
    settings: Settings,
    question: str,
    runners: list[StreamRunner],
) -> StreamRunner | None:
    def start_runner(model: str, price_in: float, price_out: float) -> StreamRunner:
        runner = StreamRunner(model=model, price_in=price_in, price_out=price_out)
        runner.task = state.track_task(asyncio.create_task(_run_stream(state, runner, question)))
        runners.append(runner)
        return runner

    r1 = start_runner(settings.first_model, settings.first_price_in, settings.first_price_out)

    r1_ok = asyncio.create_task(_wait_event(r1.first_text_event))
    r1_fail = asyncio.create_task(_wait_event(r1.failed_event))
    try:
        done, pending = await asyncio.wait(
            {r1_ok, r1_fail},
            timeout=state.hedge_delay,
            return_when=asyncio.FIRST_COMPLETED,
        )
    finally:
        for t in (r1_ok, r1_fail):
            if not t.done():
                t.cancel()

    if r1.first_text_event.is_set():
        return r1

    if not settings.second_model:
        if r1.failed_event.is_set():
            return None
        r1_ok2 = asyncio.create_task(_wait_event(r1.first_text_event))
        r1_fail2 = asyncio.create_task(_wait_event(r1.failed_event))
        try:
            await asyncio.wait({r1_ok2, r1_fail2}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for t in (r1_ok2, r1_fail2):
                if not t.done():
                    t.cancel()
        return r1 if r1.first_text_event.is_set() else None

    r2 = start_runner(settings.second_model, settings.second_price_in, settings.second_price_out)

    # Race whichever produces first text (ignoring whichever fails if the other is still alive)
    active: list[StreamRunner] = []
    if not r1.failed_event.is_set():
        active.append(r1)
    if not r2.failed_event.is_set():
        active.append(r2)

    while active:
        for r in active:
            if r.first_text_event.is_set():
                return r

        waiters: dict[asyncio.Task[None], tuple[StreamRunner, str]] = {}
        for r in active:
            waiters[asyncio.create_task(_wait_event(r.first_text_event))] = (r, "ok")
            waiters[asyncio.create_task(_wait_event(r.failed_event))] = (r, "fail")

        try:
            done_set, _ = await asyncio.wait(waiters.keys(), return_when=asyncio.FIRST_COMPLETED)
        finally:
            for w in waiters:
                if not w.done():
                    w.cancel()

        for w in done_set:
            runner, kind = waiters[w]
            if kind == "ok":
                return runner
            if runner in active:
                active.remove(runner)

    return None


def _handle_streaming(
    state: ServiceState,
    settings: Settings,
    question: str,
) -> StreamingResponse:
    cached = state.get_cached(question)
    if cached is not None:
        async def cached_stream() -> AsyncIterator[str]:
            state.write_log(
                settings,
                {
                    "question": question,
                    "cost_usd": 0.0,
                    "cached": True,
                    "stream": True,
                },
            )
            yield f"data: {json.dumps({'text': cached})}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(
            cached_stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    async def event_stream() -> AsyncIterator[str]:
        runners: list[StreamRunner] = []
        logged = False
        try:
            winner = await _pick_stream_winner(state, settings, question, runners)
            if winner is None:
                state.write_log(
                    settings,
                    {
                        "question": question,
                        "cost_usd": sum(r.cost_usd for r in runners),
                        "cached": False,
                        "stream": True,
                        "error": True,
                    },
                )
                logged = True
                yield f"data: {json.dumps({'error': 'Both models failed'})}\n\n"
                yield "data: [DONE]\n\n"
                return

            while True:
                kind, payload = await winner.queue.get()
                if kind == "chunk":
                    yield f"data: {json.dumps({'text': payload})}\n\n"
                elif kind == "done":
                    full_text, is_complete = payload
                    if is_complete:
                        state.set_cached(question, full_text, settings.cache_seconds)
                    state.write_log(
                        settings,
                        {
                            "question": question,
                            "cost_usd": sum(r.cost_usd for r in runners),
                            "cached": False,
                            "stream": True,
                            "model": winner.model,
                        },
                    )
                    logged = True
                    yield "data: [DONE]\n\n"
                    break
                elif kind == "error":
                    state.write_log(
                        settings,
                        {
                            "question": question,
                            "cost_usd": sum(r.cost_usd for r in runners),
                            "cached": False,
                            "stream": True,
                            "model": winner.model,
                            "error": True,
                        },
                    )
                    logged = True
                    yield f"data: {json.dumps({'error': str(payload)})}\n\n"
                    yield "data: [DONE]\n\n"
                    break
        except BaseException:
            if not logged and runners:
                all_done = all(r.task is not None and r.task.done() for r in runners)
                if all_done:
                    state.write_log(
                        settings,
                        {
                            "question": question,
                            "cost_usd": sum(r.cost_usd for r in runners),
                            "cached": False,
                            "stream": True,
                        },
                    )
                    logged = True
                else:
                    state.track_task(
                        asyncio.create_task(
                            _finalize_streaming_log(state, settings, question, runners)
                        )
                    )
                    logged = True
            raise

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def create_app(client: Any = None, hedge_delay: float = 2.0) -> FastAPI:
    state = ServiceState(client=client, hedge_delay=hedge_delay)

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        yield
        if state.background_tasks:
            await asyncio.gather(*list(state.background_tasks), return_exceptions=True)

    application = FastAPI(lifespan=lifespan)
    application.state.service = state

    @application.post("/ask")
    async def ask(request: AskRequest) -> Any:
        settings = Settings.from_env()
        if request.stream:
            return _handle_streaming(state, settings, request.question)
        return await _handle_non_streaming(state, settings, request.question)

    @application.get("/stats")
    async def stats() -> dict[str, float]:
        return {"total_cost_usd": state.total_cost_usd}

    return application


app = create_app()
