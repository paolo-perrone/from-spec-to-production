from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time
from typing import Any, AsyncIterator

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from google import genai
from pydantic import BaseModel


DEFAULT_HEDGE_TIMEOUT_SECONDS = 2.0
DEFAULT_CACHE_SECONDS = 3600.0
DEFAULT_LOG_FILE = "requests.jsonl"


class AskRequest(BaseModel):
    question: str
    stream: bool = False


@dataclass
class Settings:
    first_model: str
    second_model: str
    first_price_in: float
    first_price_out: float
    second_price_in: float
    second_price_out: float
    cache_seconds: float
    log_file: Path
    hedge_timeout: float

    @classmethod
    def from_env(cls, hedge_timeout_override: float | None = None) -> Settings:
        def _float_env(name: str, default: float = 0.0) -> float:
            raw = os.environ.get(name)
            return float(raw) if raw not in (None, "") else default

        return cls(
            first_model=os.environ.get("FIRST_MODEL", "gemini-2.5-flash"),
            second_model=os.environ.get("SECOND_MODEL", "gemini-2.5-flash-lite"),
            first_price_in=_float_env("FIRST_PRICE_IN", 0.0),
            first_price_out=_float_env("FIRST_PRICE_OUT", 0.0),
            second_price_in=_float_env("SECOND_PRICE_IN", 0.0),
            second_price_out=_float_env("SECOND_PRICE_OUT", 0.0),
            cache_seconds=_float_env("CACHE_SECONDS", DEFAULT_CACHE_SECONDS),
            log_file=Path(os.environ.get("LOG_FILE") or DEFAULT_LOG_FILE),
            hedge_timeout=(
                hedge_timeout_override
                if hedge_timeout_override is not None
                else _float_env("HEDGE_TIMEOUT_SECONDS", DEFAULT_HEDGE_TIMEOUT_SECONDS)
            ),
        )

    def prices_for(self, model: str) -> tuple[float, float]:
        if model == self.first_model:
            return self.first_price_in, self.first_price_out
        if model == self.second_model:
            return self.second_price_in, self.second_price_out
        return 0.0, 0.0


@dataclass
class CacheEntry:
    answer: str
    expires_at: float


@dataclass
class ModelAttempt:
    model: str
    is_stream: bool
    ready_future: asyncio.Future[bool]
    queue: asyncio.Queue[str | None] | None = None
    answer: str | None = None
    is_complete: bool = False
    cost_usd: float = 0.0
    error: str | None = None
    task: asyncio.Task[None] | None = None


@dataclass
class AppState:
    settings: Settings | None = None
    client: Any = None
    hedge_timeout_override: float | None = None
    total_cost_usd: float = 0.0
    cache: dict[str, CacheEntry] = field(default_factory=dict)
    background_tasks: set[asyncio.Task[None]] = field(default_factory=set)

    def ensure_initialized(self) -> Settings:
        if self.settings is None:
            self.settings = Settings.from_env(self.hedge_timeout_override)
        if self.client is None:
            self.client = genai.Client()
        return self.settings

    def track_task(self, task: asyncio.Task[None]) -> None:
        self.background_tasks.add(task)
        task.add_done_callback(self.background_tasks.discard)

    def get_cached(self, question: str) -> str | None:
        entry = self.cache.get(question)
        if entry is None:
            return None
        if time.monotonic() >= entry.expires_at:
            self.cache.pop(question, None)
            return None
        return entry.answer

    def set_cached(self, question: str, answer: str) -> None:
        settings = self.ensure_initialized()
        if settings.cache_seconds <= 0:
            return
        self.cache[question] = CacheEntry(
            answer=answer,
            expires_at=time.monotonic() + settings.cache_seconds,
        )

    def add_cost(self, cost_usd: float) -> None:
        if cost_usd:
            self.total_cost_usd += cost_usd

    def write_log(
        self,
        *,
        question: str,
        cost_usd: float,
        cached: bool,
        models: list[str],
        stream: bool,
        status: str,
    ) -> None:
        settings = self.ensure_initialized()
        log_path = settings.log_file
        if log_path.parent and not log_path.parent.exists():
            log_path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "question": question,
            "cost_usd": cost_usd,
            "cached": cached,
            "models": models,
            "stream": stream,
            "status": status,
        }
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")


def _finish_reason_name(response: Any) -> str | None:
    candidates = getattr(response, "candidates", None)
    if not candidates:
        return None
    fr = getattr(candidates[0], "finish_reason", None)
    if fr is None:
        return None
    return getattr(fr, "value", str(fr))


def _is_prompt_blocked(response: Any) -> bool:
    pf = getattr(response, "prompt_feedback", None)
    if pf is None:
        return False
    br = getattr(pf, "block_reason", None)
    if br is None:
        return False
    name = getattr(br, "value", str(br))
    return name not in ("", "NONE", "BLOCK_REASON_UNSPECIFIED")


def _safe_text(response: Any) -> str:
    try:
        text = getattr(response, "text", None)
    except Exception:
        return ""
    return text if isinstance(text, str) else ""


def _compute_cost(usage: Any, price_in: float, price_out: float) -> float:
    if usage is None:
        return 0.0
    prompt_tokens = getattr(usage, "prompt_token_count", None) or 0
    cand_tokens = getattr(usage, "candidates_token_count", None) or 0
    thought_tokens = getattr(usage, "thoughts_token_count", None) or 0
    out_tokens = cand_tokens + thought_tokens
    return (prompt_tokens * price_in + out_tokens * price_out) / 1_000_000.0


def _resolve_ready(attempt: ModelAttempt, success: bool) -> None:
    if not attempt.ready_future.done():
        attempt.ready_future.set_result(success)


async def _run_non_stream_attempt(state: AppState, attempt: ModelAttempt, question: str) -> None:
    settings = state.ensure_initialized()
    price_in, price_out = settings.prices_for(attempt.model)
    usage = None
    succeeded = False
    try:
        response = await state.client.aio.models.generate_content(
            model=attempt.model,
            contents=question,
        )
        usage = getattr(response, "usage_metadata", None)
        text = _safe_text(response)
        fr = _finish_reason_name(response)
        blocked = _is_prompt_blocked(response)

        if blocked or not text:
            attempt.error = f"blocked_or_empty:{fr}"
        else:
            attempt.answer = text
            # Only complete if finish_reason is STOP (or absent on minimal mocks with no candidates)
            candidates = getattr(response, "candidates", None)
            if candidates is not None:
                attempt.is_complete = fr == "STOP"
            else:
                attempt.is_complete = True
            succeeded = True
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        attempt.error = str(exc)
    finally:
        attempt.cost_usd = _compute_cost(usage, price_in, price_out)
        state.add_cost(attempt.cost_usd)
        if succeeded and attempt.is_complete and attempt.answer is not None:
            state.set_cached(question, attempt.answer)
        _resolve_ready(attempt, succeeded)


async def _run_stream_attempt(state: AppState, attempt: ModelAttempt, question: str) -> None:
    settings = state.ensure_initialized()
    price_in, price_out = settings.prices_for(attempt.model)
    assert attempt.queue is not None
    usage = None
    finish_reason: str | None = None
    has_candidates = False
    parts: list[str] = []
    sent_first = False
    stream_error = False

    try:
        stream = await state.client.aio.models.generate_content_stream(
            model=attempt.model,
            contents=question,
        )
        async for chunk in stream:
            chunk_usage = getattr(chunk, "usage_metadata", None)
            if chunk_usage is not None:
                usage = chunk_usage
            if _is_prompt_blocked(chunk):
                stream_error = True
                attempt.error = "prompt_blocked"
                break
            cands = getattr(chunk, "candidates", None)
            if cands:
                has_candidates = True
                fr = _finish_reason_name(chunk)
                if fr is not None:
                    finish_reason = fr
            piece = _safe_text(chunk)
            if piece:
                parts.append(piece)
                await attempt.queue.put(piece)
                if not sent_first:
                    sent_first = True
                    _resolve_ready(attempt, True)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        stream_error = True
        attempt.error = str(exc)
    finally:
        attempt.cost_usd = _compute_cost(usage, price_in, price_out)
        state.add_cost(attempt.cost_usd)
        if sent_first:
            full_text = "".join(parts)
            attempt.answer = full_text
            if not stream_error:
                attempt.is_complete = (finish_reason == "STOP") if has_candidates else True
                if attempt.is_complete and full_text:
                    state.set_cached(question, full_text)
        else:
            if attempt.error is None:
                attempt.error = f"empty_stream:{finish_reason}"
        await attempt.queue.put(None)
        _resolve_ready(attempt, sent_first)


def _start_attempt(
    state: AppState,
    loop: asyncio.AbstractEventLoop,
    model: str,
    question: str,
    is_stream: bool,
) -> ModelAttempt:
    attempt = ModelAttempt(
        model=model,
        is_stream=is_stream,
        ready_future=loop.create_future(),
        queue=asyncio.Queue() if is_stream else None,
    )
    coro = (
        _run_stream_attempt(state, attempt, question)
        if is_stream
        else _run_non_stream_attempt(state, attempt, question)
    )
    task = asyncio.create_task(coro)
    attempt.task = task
    state.track_task(task)
    return attempt


@dataclass
class HedgedExecution:
    question: str
    stream: bool
    launched: list[ModelAttempt] = field(default_factory=list)
    winner_future: asyncio.Future[ModelAttempt | None] | None = None
    finalize_task: asyncio.Task[None] | None = None
    caller_disconnected: bool = False


async def _execute_hedged(state: AppState, question: str, stream: bool, exec_ctx: HedgedExecution) -> None:
    settings = state.ensure_initialized()
    loop = asyncio.get_running_loop()
    assert exec_ctx.winner_future is not None

    first = _start_attempt(state, loop, settings.first_model, question, stream)
    exec_ctx.launched.append(first)
    winner: ModelAttempt | None = None

    try:
        try:
            first_ok = await asyncio.wait_for(
                asyncio.shield(first.ready_future),
                timeout=settings.hedge_timeout,
            )
            if first_ok:
                winner = first
        except asyncio.TimeoutError:
            pass

        if winner is None:
            second = _start_attempt(state, loop, settings.second_model, question, stream)
            exec_ctx.launched.append(second)

            if first.ready_future.done():
                # First already failed before timeout; wait for second.
                second_ok = await second.ready_future
                if second_ok:
                    winner = second
            else:
                # Race both ready_futures; if the first to resolve failed, wait for the other.
                pending: set[asyncio.Future[bool]] = {first.ready_future, second.ready_future}
                attempts_by_future = {
                    first.ready_future: first,
                    second.ready_future: second,
                }
                while pending and winner is None:
                    done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                    for fut in done:
                        ok = fut.result()
                        if ok:
                            winner = attempts_by_future[fut]
                            break
    finally:
        if not exec_ctx.winner_future.done():
            exec_ctx.winner_future.set_result(winner)

    # Wait for all launched model tasks to complete so both costs are in total_cost_usd and LOG_FILE.
    tasks = [a.task for a in exec_ctx.launched if a.task is not None]
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)

    total_req_cost = sum(a.cost_usd for a in exec_ctx.launched)
    if exec_ctx.caller_disconnected:
        status = "disconnected"
    elif winner is not None:
        status = "ok"
    else:
        status = "error"

    state.write_log(
        question=question,
        cost_usd=total_req_cost,
        cached=False,
        models=[a.model for a in exec_ctx.launched],
        stream=stream,
        status=status,
    )


def create_app(client: Any = None, hedge_timeout: float | None = None) -> FastAPI:
    state = AppState(client=client, hedge_timeout_override=hedge_timeout)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        state.ensure_initialized()
        try:
            yield
        finally:
            if state.background_tasks:
                await asyncio.wait(list(state.background_tasks), timeout=5.0)

    app = FastAPI(lifespan=lifespan)
    app.state.service = state

    @app.get("/stats")
    async def stats() -> dict[str, float]:
        state.ensure_initialized()
        return {"total_cost_usd": state.total_cost_usd}

    @app.post("/ask", response_model=None)
    async def ask(req: AskRequest) -> dict[str, str] | StreamingResponse:
        state.ensure_initialized()
        cached_answer = state.get_cached(req.question)
        if cached_answer is not None:
            state.write_log(
                question=req.question,
                cost_usd=0.0,
                cached=True,
                models=[],
                stream=req.stream,
                status="ok",
            )
            if req.stream:
                async def cached_sse() -> AsyncIterator[str]:
                    if cached_answer:
                        yield f"data: {json.dumps({'text': cached_answer})}\n\n"
                    yield "data: [DONE]\n\n"

                return StreamingResponse(cached_sse(), media_type="text/event-stream")
            return {"answer": cached_answer}

        loop = asyncio.get_running_loop()
        exec_ctx = HedgedExecution(
            question=req.question,
            stream=req.stream,
            winner_future=loop.create_future(),
        )
        finalize_task = asyncio.create_task(_execute_hedged(state, req.question, req.stream, exec_ctx))
        exec_ctx.finalize_task = finalize_task
        state.track_task(finalize_task)

        try:
            assert exec_ctx.winner_future is not None
            winner = await asyncio.shield(exec_ctx.winner_future)
        except asyncio.CancelledError:
            exec_ctx.caller_disconnected = True
            raise

        if winner is None:
            if all(a.task is not None and a.task.done() for a in exec_ctx.launched):
                await finalize_task
            raise HTTPException(status_code=502, detail="All models failed to produce an answer")

        if not req.stream:
            # If all launched model tasks are already finished, wait for the log write before returning.
            if all(a.task is not None and a.task.done() for a in exec_ctx.launched):
                await finalize_task
            return {"answer": winner.answer or ""}

        async def sse_generator() -> AsyncIterator[str]:
            assert winner.queue is not None
            try:
                while True:
                    piece = await winner.queue.get()
                    if piece is None:
                        break
                    yield f"data: {json.dumps({'text': piece})}\n\n"
                if all(a.task is not None and a.task.done() for a in exec_ctx.launched):
                    await finalize_task
                yield "data: [DONE]\n\n"
            except asyncio.CancelledError:
                exec_ctx.caller_disconnected = True
                raise

        return StreamingResponse(sse_generator(), media_type="text/event-stream")

    return app


app = create_app()
