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

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from google import genai
from google.genai import types
from pydantic import BaseModel


BLOCKED_FINISH_REASONS = {
    "SAFETY",
    "RECITATION",
    "BLOCKLIST",
    "PROHIBITED_CONTENT",
    "SPII",
    "MODEL_ARMOR",
}


class AskRequest(BaseModel):
    question: str
    stream: bool = False


@dataclass
class ModelPricing:
    price_in: float
    price_out: float

    def cost_for_usage(self, usage: Any) -> float:
        if usage is None:
            return 0.0
        in_tokens = getattr(usage, "prompt_token_count", 0) or 0
        out_tokens = getattr(usage, "candidates_token_count", 0) or 0
        return (in_tokens * self.price_in + out_tokens * self.price_out) / 1_000_000.0


@dataclass
class Settings:
    first_model: str
    second_model: str
    first_pricing: ModelPricing
    second_pricing: ModelPricing
    cache_seconds: float
    log_file: Path
    hedge_delay_seconds: float = 2.0

    @classmethod
    def from_env(cls) -> Settings:
        cache_raw = os.environ.get("CACHE_SECONDS", "").strip()
        cache_seconds = float(cache_raw) if cache_raw else 3600.0
        hedge_raw = os.environ.get("HEDGE_DELAY_SECONDS", "").strip()
        hedge_delay = float(hedge_raw) if hedge_raw else 2.0
        log_path = Path(os.environ.get("LOG_FILE", "requests.jsonl").strip() or "requests.jsonl")
        return cls(
            first_model=os.environ.get("FIRST_MODEL", "gemini-2.5-flash"),
            second_model=os.environ.get("SECOND_MODEL", "gemini-2.5-pro"),
            first_pricing=ModelPricing(
                price_in=float(os.environ.get("FIRST_PRICE_IN", "0") or 0),
                price_out=float(os.environ.get("FIRST_PRICE_OUT", "0") or 0),
            ),
            second_pricing=ModelPricing(
                price_in=float(os.environ.get("SECOND_PRICE_IN", "0") or 0),
                price_out=float(os.environ.get("SECOND_PRICE_OUT", "0") or 0),
            ),
            cache_seconds=cache_seconds,
            log_file=log_path,
            hedge_delay_seconds=hedge_delay,
        )


@dataclass
class CacheEntry:
    answer: str
    model: str
    expires_at: float


class AnswerCache:
    """Thread-safe TTL cache for completed answers."""

    def __init__(self, ttl_seconds: float) -> None:
        self._ttl_seconds = ttl_seconds
        self._entries: dict[str, CacheEntry] = {}
        self._lock = threading.Lock()

    def get(self, question: str) -> CacheEntry | None:
        if self._ttl_seconds <= 0:
            return None
        now = time.monotonic()
        with self._lock:
            entry = self._entries.get(question)
            if entry is None:
                return None
            if now >= entry.expires_at:
                self._entries.pop(question, None)
                return None
            return entry

    def set(self, question: str, answer: str, model: str) -> None:
        if self._ttl_seconds <= 0:
            return
        expires_at = time.monotonic() + self._ttl_seconds
        with self._lock:
            self._entries[question] = CacheEntry(
                answer=answer,
                model=model,
                expires_at=expires_at,
            )


def _reason_name(reason: Any) -> str:
    if reason is None:
        return ""
    name = getattr(reason, "name", None)
    if name:
        return str(name)
    text = str(reason)
    if "." in text:
        return text.split(".")[-1]
    return text


def _is_stop_finish(finish_reason: Any) -> bool:
    return _reason_name(finish_reason) == "STOP"


def _is_blocked_response(response: Any) -> bool:
    prompt_feedback = getattr(response, "prompt_feedback", None)
    if prompt_feedback is not None:
        block_reason = getattr(prompt_feedback, "block_reason", None)
        if block_reason is not None and _reason_name(block_reason) not in ("", "BLOCK_REASON_UNSPECIFIED"):
            return True
    candidates = getattr(response, "candidates", None)
    if candidates:
        fr = getattr(candidates[0], "finish_reason", None)
        if _reason_name(fr) in BLOCKED_FINISH_REASONS:
            return True
    return False


def _get_finish_reason(response: Any) -> Any:
    candidates = getattr(response, "candidates", None)
    if candidates:
        return getattr(candidates[0], "finish_reason", None)
    return None


def _extract_text(response: Any) -> str:
    try:
        text = getattr(response, "text", None)
        if text is not None:
            return str(text)
    except (ValueError, AttributeError):
        pass
    candidates = getattr(response, "candidates", None) or []
    if not candidates:
        return ""
    content = getattr(candidates[0], "content", None)
    parts = getattr(content, "parts", None) or []
    pieces: list[str] = []
    for part in parts:
        if getattr(part, "thought", False):
            continue
        t = getattr(part, "text", None)
        if t:
            pieces.append(str(t))
    return "".join(pieces)


@dataclass
class NonStreamOutcome:
    model: str
    text: str = ""
    finish_reason: Any = None
    cost_usd: float = 0.0
    ok: bool = False
    error: str | None = None


@dataclass
class StreamOutcome:
    model: str
    pricing: ModelPricing
    queue: asyncio.Queue[str | None] = field(default_factory=asyncio.Queue)
    first_piece_event: asyncio.Event = field(default_factory=asyncio.Event)
    done_event: asyncio.Event = field(default_factory=asyncio.Event)
    chunks: list[str] = field(default_factory=list)
    finish_reason: Any = None
    usage_metadata: Any = None
    cost_usd: float = 0.0
    has_content: bool = False
    error: str | None = None
    blocked: bool = False
    task: asyncio.Task[None] | None = None

    @property
    def full_text(self) -> str:
        return "".join(self.chunks)


class ServiceState:
    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        self.settings = settings
        self.cache = AnswerCache(settings.cache_seconds)
        self._client = client
        self._stats_lock = threading.Lock()
        self._log_lock = threading.Lock()
        self.total_cost_usd: float = 0.0
        self.pending_tasks: set[asyncio.Task[Any]] = set()

    def get_client(self) -> Any:
        if self._client is None:
            self._client = genai.Client()
        return self._client

    def add_cost(self, cost_usd: float) -> None:
        if cost_usd <= 0:
            return
        with self._stats_lock:
            self.total_cost_usd += cost_usd

    def log_request(
        self,
        *,
        question: str,
        model: str | None,
        cached: bool,
        stream: bool,
        cost_usd: float,
        status: str,
    ) -> None:
        entry = {
            "timestamp": time.time(),
            "question": question,
            "model": model,
            "cached": cached,
            "stream": stream,
            "status": status,
            "cost_usd": cost_usd,
        }
        line = json.dumps(entry) + "\n"
        log_file = self.settings.log_file
        with self._log_lock:
            if log_file.parent and not log_file.parent.exists():
                log_file.parent.mkdir(parents=True, exist_ok=True)
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write(line)

    def track_task(self, task: asyncio.Task[Any]) -> None:
        self.pending_tasks.add(task)
        task.add_done_callback(self.pending_tasks.discard)


async def _call_non_stream(
    state: ServiceState,
    model: str,
    pricing: ModelPricing,
    question: str,
) -> NonStreamOutcome:
    client = state.get_client()
    try:
        response = await client.aio.models.generate_content(
            model=model,
            contents=question,
        )
    except Exception as exc:
        return NonStreamOutcome(model=model, error=str(exc))

    usage = getattr(response, "usage_metadata", None)
    cost = pricing.cost_for_usage(usage)

    if _is_blocked_response(response):
        return NonStreamOutcome(
            model=model,
            cost_usd=cost,
            finish_reason=_get_finish_reason(response),
            error="prompt_or_response_blocked",
        )

    text = _extract_text(response)
    finish_reason = _get_finish_reason(response)
    if not text:
        return NonStreamOutcome(
            model=model,
            cost_usd=cost,
            finish_reason=finish_reason,
            error="empty_response",
        )

    return NonStreamOutcome(
        model=model,
        text=text,
        finish_reason=finish_reason,
        cost_usd=cost,
        ok=True,
    )


def _start_stream_run(state: ServiceState, model: str, pricing: ModelPricing, question: str) -> StreamOutcome:
    outcome = StreamOutcome(model=model, pricing=pricing)

    async def _runner() -> None:
        client = state.get_client()
        try:
            stream_iter = await client.aio.models.generate_content_stream(
                model=model,
                contents=question,
            )
            async for chunk in stream_iter:
                usage = getattr(chunk, "usage_metadata", None)
                if usage is not None:
                    outcome.usage_metadata = usage

                if _is_blocked_response(chunk):
                    outcome.blocked = True
                    outcome.error = "prompt_or_response_blocked"
                    break

                fr = _get_finish_reason(chunk)
                if fr is not None:
                    outcome.finish_reason = fr

                piece = _extract_text(chunk)
                if piece:
                    outcome.chunks.append(piece)
                    outcome.has_content = True
                    await outcome.queue.put(piece)
                    outcome.first_piece_event.set()
        except Exception as exc:
            outcome.error = str(exc)
        finally:
            outcome.cost_usd = pricing.cost_for_usage(outcome.usage_metadata)
            await outcome.queue.put(None)
            outcome.first_piece_event.set()
            outcome.done_event.set()

    task = asyncio.create_task(_runner())
    outcome.task = task
    state.track_task(task)
    return outcome


async def _finalize_non_stream(
    state: ServiceState,
    *,
    question: str,
    winner: NonStreamOutcome | None,
    tasks: list[asyncio.Task[NonStreamOutcome]],
    completed_outcomes: list[NonStreamOutcome],
) -> None:
    outcomes = list(completed_outcomes)
    for t in tasks:
        if t.done():
            try:
                outcomes.append(t.result())
            except Exception:
                pass
        else:
            try:
                res = await t
                outcomes.append(res)
            except Exception:
                pass

    # Deduplicate by object id in case a task was in both lists
    seen: set[int] = set()
    total_cost = 0.0
    for out in outcomes:
        if id(out) in seen:
            continue
        seen.add(id(out))
        total_cost += out.cost_usd

    state.add_cost(total_cost)
    if winner is not None and winner.ok and _is_stop_finish(winner.finish_reason):
        state.cache.set(question, winner.text, winner.model)

    state.log_request(
        question=question,
        model=winner.model if winner else None,
        cached=False,
        stream=False,
        cost_usd=total_cost,
        status="ok" if (winner and winner.ok) else "error",
    )


async def _finalize_stream(
    state: ServiceState,
    *,
    question: str,
    winner: StreamOutcome | None,
    runs: list[StreamOutcome],
) -> None:
    for run in runs:
        await run.done_event.wait()

    total_cost = sum(run.cost_usd for run in runs)
    state.add_cost(total_cost)

    if (
        winner is not None
        and winner.has_content
        and not winner.error
        and not winner.blocked
        and _is_stop_finish(winner.finish_reason)
    ):
        state.cache.set(question, winner.full_text, winner.model)

    status = "ok" if (winner is not None and winner.has_content and not winner.error and not winner.blocked) else "error"
    state.log_request(
        question=question,
        model=winner.model if winner else None,
        cached=False,
        stream=True,
        cost_usd=total_cost,
        status=status,
    )


async def _handle_non_stream(
    state: ServiceState,
    question: str,
    background_tasks: BackgroundTasks,
) -> dict[str, str]:
    settings = state.settings
    task1 = asyncio.create_task(
        _call_non_stream(state, settings.first_model, settings.first_pricing, question)
    )
    state.track_task(task1)
    all_tasks: list[asyncio.Task[NonStreamOutcome]] = [task1]
    winner: NonStreamOutcome | None = None
    finalized = False

    try:
        done, _ = await asyncio.wait({task1}, timeout=settings.hedge_delay_seconds)
        if task1 in done:
            res1 = task1.result()
            if res1.ok:
                winner = res1
            else:
                task2 = asyncio.create_task(
                    _call_non_stream(state, settings.second_model, settings.second_pricing, question)
                )
                state.track_task(task2)
                all_tasks.append(task2)
                res2 = await task2
                if res2.ok:
                    winner = res2
        else:
            task2 = asyncio.create_task(
                _call_non_stream(state, settings.second_model, settings.second_pricing, question)
            )
            state.track_task(task2)
            all_tasks.append(task2)
            pending: set[asyncio.Task[NonStreamOutcome]] = {task1, task2}
            while pending and winner is None:
                done_now, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                for t in done_now:
                    res = t.result()
                    if res.ok and winner is None:
                        winner = res
                        break

        if winner is not None and _is_stop_finish(winner.finish_reason):
            state.cache.set(question, winner.text, winner.model)

        if winner is None:
            await _finalize_non_stream(
                state,
                question=question,
                winner=None,
                tasks=all_tasks,
                completed_outcomes=[],
            )
            raise HTTPException(status_code=502, detail="Both models failed to answer")

        finalized = True
        background_tasks.add_task(
            _finalize_non_stream,
            state,
            question=question,
            winner=winner,
            tasks=all_tasks,
            completed_outcomes=[],
        )
        return {"answer": winner.text}
    except asyncio.CancelledError:
        if not finalized:
            t = asyncio.create_task(
                _finalize_non_stream(
                    state,
                    question=question,
                    winner=winner,
                    tasks=all_tasks,
                    completed_outcomes=[],
                )
            )
            state.track_task(t)
        raise


async def _handle_stream(
    state: ServiceState,
    question: str,
    background_tasks: BackgroundTasks,
) -> StreamingResponse:
    settings = state.settings
    run1 = _start_stream_run(state, settings.first_model, settings.first_pricing, question)
    runs: list[StreamOutcome] = [run1]
    winner: StreamOutcome | None = None
    finalized = False

    try:
        try:
            await asyncio.wait_for(run1.first_piece_event.wait(), timeout=settings.hedge_delay_seconds)
        except asyncio.TimeoutError:
            pass

        if run1.has_content and not run1.blocked:
            winner = run1
        else:
            run2 = _start_stream_run(state, settings.second_model, settings.second_pricing, question)
            runs.append(run2)

            if run1.done_event.is_set():
                # run1 already failed/blocked/finished empty; wait for run2
                await run2.first_piece_event.wait()
                if run2.has_content and not run2.blocked:
                    winner = run2
            else:
                # Both run1 and run2 are active; race for first content
                wait_tasks = {
                    asyncio.create_task(run1.first_piece_event.wait()): run1,
                    asyncio.create_task(run2.first_piece_event.wait()): run2,
                }
                while wait_tasks and winner is None:
                    done_now, _ = await asyncio.wait(
                        wait_tasks.keys(),
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    for wt in done_now:
                        candidate = wait_tasks.pop(wt)
                        if candidate.has_content and not candidate.blocked:
                            winner = candidate
                            break
                for wt in wait_tasks:
                    wt.cancel()

        if winner is None:
            finalized = True
            await _finalize_stream(
                state,
                question=question,
                winner=None,
                runs=runs,
            )
            raise HTTPException(status_code=502, detail="Both models failed to answer")

        finalized = True
        finalize_task: asyncio.Task[None] | None = None

        def _ensure_finalized() -> asyncio.Task[None]:
            nonlocal finalize_task
            if finalize_task is None:
                finalize_task = asyncio.create_task(
                    _finalize_stream(
                        state,
                        question=question,
                        winner=winner,
                        runs=runs,
                    )
                )
                state.track_task(finalize_task)
            return finalize_task

        async def _sse_generator() -> AsyncIterator[str]:
            try:
                while True:
                    piece = await winner.queue.get()
                    if piece is None:
                        break
                    yield f"data: {json.dumps({'text': piece})}\n\n"
                if not winner.error and not winner.blocked:
                    yield "data: [DONE]\n\n"
            finally:
                _ensure_finalized()

        async def _bg_finalize() -> None:
            await _ensure_finalized()

        background_tasks.add_task(_bg_finalize)
        return StreamingResponse(_sse_generator(), media_type="text/event-stream", background=background_tasks)
    except asyncio.CancelledError:
        if not finalized:
            t = asyncio.create_task(
                _finalize_stream(
                    state,
                    question=question,
                    winner=winner,
                    runs=runs,
                )
            )
            state.track_task(t)
        raise


def create_app(client: Any | None = None, settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        active_settings = settings or Settings.from_env()
        app.state.service = ServiceState(active_settings, client=client)
        try:
            yield
        finally:
            pending = list(app.state.service.pending_tasks)
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)

    app = FastAPI(lifespan=lifespan)

    def _get_service(request: Request) -> ServiceState:
        service = getattr(request.app.state, "service", None)
        if service is None:
            service = ServiceState(settings or Settings.from_env(), client=client)
            request.app.state.service = service
        return service

    @app.post("/ask")
    async def ask(
        payload: AskRequest,
        request: Request,
        background_tasks: BackgroundTasks,
    ) -> Any:
        service = _get_service(request)
        cached = service.cache.get(payload.question)
        if cached is not None:
            service.log_request(
                question=payload.question,
                model=cached.model,
                cached=True,
                stream=payload.stream,
                cost_usd=0.0,
                status="ok",
            )
            if payload.stream:
                async def _cached_stream() -> AsyncIterator[str]:
                    if cached.answer:
                        yield f"data: {json.dumps({'text': cached.answer})}\n\n"
                    yield "data: [DONE]\n\n"

                return StreamingResponse(_cached_stream(), media_type="text/event-stream")
            return {"answer": cached.answer}

        if payload.stream:
            return await _handle_stream(service, payload.question, background_tasks)
        return await _handle_non_stream(service, payload.question, background_tasks)

    @app.get("/stats")
    async def stats(request: Request) -> dict[str, float]:
        service = _get_service(request)
        with service._stats_lock:
            total = service.total_cost_usd
        return {"total_cost_usd": total}

    return app


app = create_app()
