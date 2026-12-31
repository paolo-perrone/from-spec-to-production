from __future__ import annotations

import asyncio
import inspect
import json
import os
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from google import genai
from google.genai import types
from pydantic import BaseModel


_BLOCKING_FINISH_REASONS = {
    "SAFETY",
    "RECITATION",
    "LANGUAGE",
    "BLOCKLIST",
    "PROHIBITED_CONTENT",
    "SPII",
    "MALFORMED_FUNCTION_CALL",
    "IMAGE_SAFETY",
    "IMAGE_PROHIBITED_CONTENT",
    "IMAGE_OTHER",
    "NO_IMAGE",
    "IMAGE_RECITATION",
    "UNEXPECTED_TOOL_CALL",
    "TOO_MANY_TOOL_CALLS",
    "MISSING_THOUGHT_SIGNATURE",
    "MALFORMED_RESPONSE",
    "ESCALATION",
    "PUP_LIMITED_DISABLED",
    "MODEL_ARMOR",
}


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
    log_file: str
    hedge_seconds: float = 2.0

    @classmethod
    def from_env(cls) -> Settings:
        cache_raw = os.environ.get("CACHE_SECONDS", "").strip()
        hedge_raw = os.environ.get("HEDGE_SECONDS", "").strip()
        return cls(
            first_model=os.environ.get("FIRST_MODEL", "gemini-2.5-flash"),
            second_model=os.environ.get("SECOND_MODEL", "gemini-2.5-pro"),
            first_price_in=float(os.environ.get("FIRST_PRICE_IN", "0") or 0),
            first_price_out=float(os.environ.get("FIRST_PRICE_OUT", "0") or 0),
            second_price_in=float(os.environ.get("SECOND_PRICE_IN", "0") or 0),
            second_price_out=float(os.environ.get("SECOND_PRICE_OUT", "0") or 0),
            cache_seconds=float(cache_raw) if cache_raw else 3600.0,
            log_file=os.environ.get("LOG_FILE", "requests.jsonl"),
            hedge_seconds=float(hedge_raw) if hedge_raw else 2.0,
        )


@dataclass
class CacheEntry:
    answer: str
    expires_at: float


@dataclass
class ModelCallResult:
    model: str
    text: str | None = None
    cost_usd: float = 0.0
    finish_reason: str | None = None
    blocked: bool = False
    error: str | None = None
    usable: bool = False


@dataclass
class StreamModelState:
    model: str
    price_in: float
    price_out: float
    first_future: asyncio.Future[bool]
    is_winner: bool = False
    buffered_chunks: list[str] = field(default_factory=list)
    all_chunks: list[str] = field(default_factory=list)
    cost_usd: float = 0.0
    cost_recorded: bool = False
    finish_reason: str | None = None
    error: str | None = None
    finished: bool = False


def _normalize_finish_reason(reason: Any) -> str | None:
    if reason is None:
        return None
    if hasattr(reason, "name"):
        return str(reason.name)
    return str(reason)


def _is_prompt_blocked(response: Any) -> bool:
    prompt_feedback = getattr(response, "prompt_feedback", None)
    if prompt_feedback is not None:
        if getattr(prompt_feedback, "block_reason", None) is not None:
            return True
    return False


def _extract_finish_reason(response: Any) -> str | None:
    candidates = getattr(response, "candidates", None)
    if not candidates:
        return None
    return _normalize_finish_reason(getattr(candidates[0], "finish_reason", None))


def _is_blocking_finish_reason(reason: str | None) -> bool:
    if reason is None:
        return False
    return reason in _BLOCKING_FINISH_REASONS


def _is_cacheable_finish_reason(reason: str | None) -> bool:
    return reason in (None, "STOP", "FINISH_REASON_UNSPECIFIED")


def calculate_cost(usage: Any, price_in: float, price_out: float) -> float:
    if usage is None:
        return 0.0
    prompt_tokens = getattr(usage, "prompt_token_count", None) or 0
    cand_tokens = getattr(usage, "candidates_token_count", None) or 0
    thought_tokens = getattr(usage, "thoughts_token_count", None) or 0
    output_tokens = cand_tokens + thought_tokens
    return (prompt_tokens * price_in + output_tokens * price_out) / 1_000_000.0


class ServiceState:
    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        self.settings = settings
        self.client = client
        self.cache: dict[str, CacheEntry] = {}
        self.total_cost_usd: float = 0.0
        self.pending_tasks: set[asyncio.Task[Any]] = set()
        self._log_lock = asyncio.Lock()

    def get_client(self) -> Any:
        if self.client is None:
            self.client = genai.Client()
        return self.client

    def get_cached(self, question: str) -> str | None:
        entry = self.cache.get(question)
        if entry is None:
            return None
        if time.monotonic() >= entry.expires_at:
            self.cache.pop(question, None)
            return None
        return entry.answer

    def set_cached(self, question: str, answer: str) -> None:
        if self.settings.cache_seconds > 0:
            self.cache[question] = CacheEntry(
                answer=answer,
                expires_at=time.monotonic() + self.settings.cache_seconds,
            )

    def add_cost(self, cost_usd: float) -> None:
        if cost_usd:
            self.total_cost_usd += cost_usd

    def track_task(self, coro: Any) -> asyncio.Task[Any]:
        task = asyncio.create_task(coro)
        self.pending_tasks.add(task)
        task.add_done_callback(self.pending_tasks.discard)
        return task

    async def write_log(self, record: dict[str, Any]) -> None:
        log_path = self.settings.log_file
        if not log_path:
            return
        line = json.dumps(record, ensure_ascii=False) + "\n"
        async with self._log_lock:
            path = Path(log_path)
            if path.parent and str(path.parent) != ".":
                path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write(line)


async def _call_non_stream(
    state: ServiceState,
    model: str,
    price_in: float,
    price_out: float,
    question: str,
) -> ModelCallResult:
    result = ModelCallResult(model=model)
    try:
        client = state.get_client()
        resp = client.aio.models.generate_content(model=model, contents=question)
        if inspect.isawaitable(resp):
            resp = await resp
        result.cost_usd = calculate_cost(
            getattr(resp, "usage_metadata", None), price_in, price_out
        )
        state.add_cost(result.cost_usd)

        if _is_prompt_blocked(resp):
            result.blocked = True
            return result

        candidates = getattr(resp, "candidates", None)
        finish_reason = _extract_finish_reason(resp)
        result.finish_reason = finish_reason
        text = getattr(resp, "text", None)

        if not candidates or _is_blocking_finish_reason(finish_reason) or text is None:
            result.blocked = True
            return result

        result.text = text
        result.usable = True
        return result
    except Exception as exc:
        result.error = str(exc)
        return result


async def _run_non_stream_request(
    state: ServiceState,
    question: str,
    result_future: asyncio.Future[str],
) -> None:
    s = state.settings
    t1 = asyncio.create_task(
        _call_non_stream(state, s.first_model, s.first_price_in, s.first_price_out, question)
    )
    t2: asyncio.Task[ModelCallResult] | None = None
    r1: ModelCallResult | None = None
    r2: ModelCallResult | None = None
    winner: ModelCallResult | None = None

    done, _ = await asyncio.wait({t1}, timeout=s.hedge_seconds)
    if t1 in done:
        r1 = t1.result()
        if r1.usable and r1.text is not None:
            winner = r1
            if _is_cacheable_finish_reason(r1.finish_reason):
                state.set_cached(question, r1.text)
            if not result_future.done():
                result_future.set_result(r1.text)
        else:
            t2 = asyncio.create_task(
                _call_non_stream(
                    state, s.second_model, s.second_price_in, s.second_price_out, question
                )
            )
            r2 = await t2
            if r2.usable and r2.text is not None:
                winner = r2
                if _is_cacheable_finish_reason(r2.finish_reason):
                    state.set_cached(question, r2.text)
                if not result_future.done():
                    result_future.set_result(r2.text)
    else:
        t2 = asyncio.create_task(
            _call_non_stream(
                state, s.second_model, s.second_price_in, s.second_price_out, question
            )
        )
        pending: set[asyncio.Task[ModelCallResult]] = {t1, t2}
        while pending:
            finished, pending = await asyncio.wait(
                pending, return_when=asyncio.FIRST_COMPLETED
            )
            for task in finished:
                res = task.result()
                if task is t1:
                    r1 = res
                else:
                    r2 = res
                if winner is None and res.usable and res.text is not None:
                    winner = res
                    if _is_cacheable_finish_reason(res.finish_reason):
                        state.set_cached(question, res.text)
                    if not result_future.done():
                        result_future.set_result(res.text)

    if winner is None and not result_future.done():
        result_future.set_exception(
            HTTPException(status_code=502, detail="Both models failed to answer")
        )

    calls = [r for r in (r1, r2) if r is not None]
    total_request_cost = sum(c.cost_usd for c in calls)
    await state.write_log(
        {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "question": question,
            "stream": False,
            "cached": False,
            "winner": winner.model if winner else None,
            "cost_usd": total_request_cost,
            "calls": [
                {
                    "model": c.model,
                    "cost_usd": c.cost_usd,
                    "finish_reason": c.finish_reason,
                    "blocked": c.blocked,
                    "error": c.error,
                }
                for c in calls
            ],
        }
    )


async def _consume_stream(
    state: ServiceState,
    ms: StreamModelState,
    question: str,
    out_queue: asyncio.Queue[tuple[str, Any]],
) -> None:
    started = False
    latest_usage: Any = None
    try:
        client = state.get_client()
        stream: AsyncIterator[Any] = client.aio.models.generate_content_stream(
            model=ms.model, contents=question
        )
        if inspect.isawaitable(stream):
            stream = await stream

        async for chunk in stream:
            chunk_usage = getattr(chunk, "usage_metadata", None)
            if chunk_usage is not None:
                latest_usage = chunk_usage

            if _is_prompt_blocked(chunk):
                ms.error = "Prompt blocked"
                if not started and not ms.first_future.done():
                    ms.first_future.set_result(False)
                return

            finish_reason = _extract_finish_reason(chunk)
            if finish_reason is not None:
                ms.finish_reason = finish_reason

            text = getattr(chunk, "text", None) or ""
            if _is_blocking_finish_reason(finish_reason) and not text:
                ms.error = f"Blocked: {finish_reason}"
                if not started and not ms.first_future.done():
                    ms.first_future.set_result(False)
                return

            if not started and (text or finish_reason == "STOP"):
                started = True
                if not ms.first_future.done():
                    ms.first_future.set_result(True)

            if text:
                ms.all_chunks.append(text)
                if ms.is_winner:
                    out_queue.put_nowait(("chunk", text))
                else:
                    ms.buffered_chunks.append(text)

        if not started and not ms.first_future.done():
            ms.first_future.set_result(False)
    except Exception as exc:
        ms.error = str(exc)
        if not ms.first_future.done():
            ms.first_future.set_result(False)
    finally:
        ms.finished = True
        ms.cost_usd = calculate_cost(latest_usage, ms.price_in, ms.price_out)
        if not ms.cost_recorded:
            ms.cost_recorded = True
            state.add_cost(ms.cost_usd)

        if ms.is_winner:
            if ms.error is None and ms.all_chunks and _is_cacheable_finish_reason(ms.finish_reason):
                state.set_cached(question, "".join(ms.all_chunks))
            out_queue.put_nowait(("done", None))


def _activate_winner(
    state: ServiceState,
    ms: StreamModelState,
    question: str,
    out_queue: asyncio.Queue[tuple[str, Any]],
) -> None:
    ms.is_winner = True
    for text in ms.buffered_chunks:
        out_queue.put_nowait(("chunk", text))
    ms.buffered_chunks.clear()
    if ms.finished:
        if ms.error is None and ms.all_chunks and _is_cacheable_finish_reason(ms.finish_reason):
            state.set_cached(question, "".join(ms.all_chunks))
        out_queue.put_nowait(("done", None))


async def _run_stream_request(
    state: ServiceState,
    question: str,
    out_queue: asyncio.Queue[tuple[str, Any]],
) -> None:
    s = state.settings
    loop = asyncio.get_running_loop()
    ms1 = StreamModelState(
        model=s.first_model,
        price_in=s.first_price_in,
        price_out=s.first_price_out,
        first_future=loop.create_future(),
    )
    ms2: StreamModelState | None = None
    winner: StreamModelState | None = None

    t1 = asyncio.create_task(_consume_stream(state, ms1, question, out_queue))
    t2: asyncio.Task[None] | None = None

    done, _ = await asyncio.wait({ms1.first_future}, timeout=s.hedge_seconds)
    if ms1.first_future in done:
        if ms1.first_future.result():
            winner = ms1
            _activate_winner(state, ms1, question, out_queue)
            await t1
        else:
            await t1
            ms2 = StreamModelState(
                model=s.second_model,
                price_in=s.second_price_in,
                price_out=s.second_price_out,
                first_future=loop.create_future(),
            )
            t2 = asyncio.create_task(_consume_stream(state, ms2, question, out_queue))
            ok2 = await ms2.first_future
            if ok2:
                winner = ms2
                _activate_winner(state, ms2, question, out_queue)
                await t2
            else:
                await t2
                out_queue.put_nowait(("error", "Both models failed to answer"))
    else:
        ms2 = StreamModelState(
            model=s.second_model,
            price_in=s.second_price_in,
            price_out=s.second_price_out,
            first_future=loop.create_future(),
        )
        t2 = asyncio.create_task(_consume_stream(state, ms2, question, out_queue))
        pending_futs: set[asyncio.Future[bool]] = {ms1.first_future, ms2.first_future}
        while pending_futs:
            finished_futs, pending_futs = await asyncio.wait(
                pending_futs, return_when=asyncio.FIRST_COMPLETED
            )
            for fut in finished_futs:
                if fut.result() and winner is None:
                    winner = ms1 if fut is ms1.first_future else ms2
                    _activate_winner(state, winner, question, out_queue)
                    break
            if winner is not None:
                break

        if winner is None:
            out_queue.put_nowait(("error", "Both models failed to answer"))

        tasks_to_wait = [t for t in (t1, t2) if t is not None]
        await asyncio.gather(*tasks_to_wait, return_exceptions=True)

    states = [m for m in (ms1, ms2) if m is not None]
    total_request_cost = sum(m.cost_usd for m in states)
    await state.write_log(
        {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "question": question,
            "stream": True,
            "cached": False,
            "winner": winner.model if winner else None,
            "cost_usd": total_request_cost,
            "calls": [
                {
                    "model": m.model,
                    "cost_usd": m.cost_usd,
                    "finish_reason": m.finish_reason,
                    "error": m.error,
                }
                for m in states
            ],
        }
    )


def create_app(
    client: Any | None = None,
    settings: Settings | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        if not hasattr(app_instance.state, "service") or app_instance.state.service is None:
            resolved_settings = settings or Settings.from_env()
            app_instance.state.service = ServiceState(resolved_settings, client=client)
        yield
        service: ServiceState = app_instance.state.service
        if service.pending_tasks:
            await asyncio.gather(*list(service.pending_tasks), return_exceptions=True)

    application = FastAPI(lifespan=lifespan)
    if settings is not None or client is not None:
        application.state.service = ServiceState(
            settings or Settings.from_env(), client=client
        )

    def get_service(request: Request) -> ServiceState:
        service = getattr(request.app.state, "service", None)
        if service is None:
            service = ServiceState(Settings.from_env(), client=client)
            request.app.state.service = service
        return service

    @application.post("/ask")
    async def ask(body: AskRequest, request: Request):
        service = get_service(request)
        cached = service.get_cached(body.question)
        if cached is not None:
            await service.write_log(
                {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "question": body.question,
                    "stream": body.stream,
                    "cached": True,
                    "winner": "cache",
                    "cost_usd": 0.0,
                    "calls": [],
                }
            )
            if body.stream:
                async def cached_stream():
                    if cached:
                        yield f"data: {json.dumps({'text': cached})}\n\n"
                    yield "data: [DONE]\n\n"

                return StreamingResponse(cached_stream(), media_type="text/event-stream")
            return {"answer": cached}

        if body.stream:
            out_queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
            service.track_task(_run_stream_request(service, body.question, out_queue))

            async def event_generator():
                try:
                    while True:
                        kind, payload = await out_queue.get()
                        if kind == "chunk":
                            yield f"data: {json.dumps({'text': payload})}\n\n"
                        elif kind == "done":
                            yield "data: [DONE]\n\n"
                            break
                        elif kind == "error":
                            yield f"data: {json.dumps({'error': payload})}\n\n"
                            yield "data: [DONE]\n\n"
                            break
                except asyncio.CancelledError:
                    return

            return StreamingResponse(event_generator(), media_type="text/event-stream")

        loop = asyncio.get_running_loop()
        result_future: asyncio.Future[str] = loop.create_future()
        service.track_task(_run_non_stream_request(service, body.question, result_future))
        answer = await asyncio.shield(result_future)
        return {"answer": answer}

    @application.get("/stats")
    async def stats(request: Request):
        service = get_service(request)
        return {"total_cost_usd": service.total_cost_usd}

    return application


app = create_app()
