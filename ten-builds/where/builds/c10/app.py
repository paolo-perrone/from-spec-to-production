import asyncio
import json
import os
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator, Optional

import google.genai as genai
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from google.genai import types
from pydantic import BaseModel


@dataclass
class ModelConfig:
    name: str
    price_in: float
    price_out: float


@dataclass
class Settings:
    first_model: ModelConfig
    second_model: ModelConfig
    cache_seconds: float
    log_file: Optional[str]
    hedge_delay: float = 2.0

    @classmethod
    def from_env(cls) -> "Settings":
        cache_raw = os.environ.get("CACHE_SECONDS", "").strip()
        cache_seconds = float(cache_raw) if cache_raw else 3600.0
        log_file = os.environ.get("LOG_FILE", "").strip() or None
        return cls(
            first_model=ModelConfig(
                name=os.environ.get("FIRST_MODEL", "gemini-2.5-flash"),
                price_in=float(os.environ.get("FIRST_PRICE_IN", "0") or 0),
                price_out=float(os.environ.get("FIRST_PRICE_OUT", "0") or 0),
            ),
            second_model=ModelConfig(
                name=os.environ.get("SECOND_MODEL", "gemini-2.5-flash-lite"),
                price_in=float(os.environ.get("SECOND_PRICE_IN", "0") or 0),
                price_out=float(os.environ.get("SECOND_PRICE_OUT", "0") or 0),
            ),
            cache_seconds=cache_seconds,
            log_file=log_file,
        )


@dataclass
class CacheEntry:
    answer: str
    expires_at: float


@dataclass
class ModelResult:
    model_name: str
    text: Optional[str]
    finish_reason: Any
    cost_usd: float
    error: Optional[Exception] = None

    @property
    def is_valid_answer(self) -> bool:
        return self.error is None and bool(self.text)

    @property
    def is_cacheable(self) -> bool:
        if not self.is_valid_answer:
            return False
        return _is_stop_reason(self.finish_reason)


@dataclass
class ServiceState:
    settings: Settings
    client: Any
    cache: dict[str, CacheEntry] = field(default_factory=dict)
    total_cost_usd: float = 0.0
    background_tasks: set[asyncio.Task] = field(default_factory=set)
    log_lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class AskRequest(BaseModel):
    question: str
    stream: bool = False


def _is_stop_reason(finish_reason: Any) -> bool:
    if finish_reason is None:
        return False
    if finish_reason == types.FinishReason.STOP:
        return True
    return str(finish_reason) in ("STOP", "FinishReason.STOP")


def _compute_cost(usage: Any, model_cfg: ModelConfig) -> float:
    if usage is None:
        return 0.0
    prompt_tokens = getattr(usage, "prompt_token_count", None) or 0
    candidates_tokens = getattr(usage, "candidates_token_count", None) or 0
    thoughts_tokens = getattr(usage, "thoughts_token_count", None) or 0
    output_tokens = candidates_tokens + thoughts_tokens
    return (
        prompt_tokens * model_cfg.price_in + output_tokens * model_cfg.price_out
    ) / 1_000_000.0


def _extract_finish_reason(response: Any) -> Any:
    candidates = getattr(response, "candidates", None)
    if not candidates:
        return None
    return getattr(candidates[0], "finish_reason", None)


async def _write_log_line(state: ServiceState, record: dict[str, Any]) -> None:
    log_file = state.settings.log_file
    if not log_file:
        return
    path = Path(log_file)
    line = json.dumps(record) + "\n"
    async with state.log_lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(line)
            f.flush()


def _track_task(state: ServiceState, task: asyncio.Task) -> None:
    state.background_tasks.add(task)
    task.add_done_callback(state.background_tasks.discard)


async def _call_non_streaming(
    state: ServiceState, model_cfg: ModelConfig, question: str
) -> ModelResult:
    try:
        resp = await state.client.aio.models.generate_content(
            model=model_cfg.name,
            contents=question,
        )
        usage = getattr(resp, "usage_metadata", None)
        cost = _compute_cost(usage, model_cfg)
        state.total_cost_usd += cost
        finish_reason = _extract_finish_reason(resp)
        text = getattr(resp, "text", None)
        return ModelResult(
            model_name=model_cfg.name,
            text=text,
            finish_reason=finish_reason,
            cost_usd=cost,
        )
    except Exception as exc:
        return ModelResult(
            model_name=model_cfg.name,
            text=None,
            finish_reason=None,
            cost_usd=0.0,
            error=exc,
        )


def _get_cached(state: ServiceState, question: str) -> Optional[str]:
    entry = state.cache.get(question)
    if entry is not None and entry.expires_at > time.monotonic():
        return entry.answer
    return None


def _set_cached(state: ServiceState, question: str, answer: str) -> None:
    if state.settings.cache_seconds <= 0:
        return
    state.cache[question] = CacheEntry(
        answer=answer,
        expires_at=time.monotonic() + state.settings.cache_seconds,
    )


async def _run_non_streaming_hedged(
    state: ServiceState,
    question: str,
    winner_future: asyncio.Future[ModelResult],
) -> None:
    first_cfg = state.settings.first_model
    second_cfg = state.settings.second_model
    hedge_delay = state.settings.hedge_delay

    t1 = asyncio.create_task(_call_non_streaming(state, first_cfg, question))
    t2: Optional[asyncio.Task[ModelResult]] = None

    done, _ = await asyncio.wait({t1}, timeout=hedge_delay)
    winner: Optional[ModelResult] = None

    if t1 in done:
        r1 = t1.result()
        if r1.is_valid_answer:
            winner = r1
        else:
            t2 = asyncio.create_task(_call_non_streaming(state, second_cfg, question))
            r2 = await t2
            if r2.is_valid_answer:
                winner = r2
    else:
        t2 = asyncio.create_task(_call_non_streaming(state, second_cfg, question))
        pending: set[asyncio.Task[ModelResult]] = {t1, t2}
        while pending and winner is None:
            done_now, pending = await asyncio.wait(
                pending, return_when=asyncio.FIRST_COMPLETED
            )
            for task in done_now:
                res = task.result()
                if res.is_valid_answer and winner is None:
                    winner = res

    if winner is not None:
        if winner.is_cacheable and winner.text is not None:
            _set_cached(state, question, winner.text)
        if not winner_future.done():
            winner_future.set_result(winner)
    else:
        if not winner_future.done():
            winner_future.set_exception(
                HTTPException(status_code=502, detail="All models failed to answer")
            )

    # Wait for all started model tasks to finish so total cost & log line are complete.
    all_tasks = [t for t in (t1, t2) if t is not None]
    results = await asyncio.gather(*all_tasks)
    total_request_cost = sum(r.cost_usd for r in results)

    await _write_log_line(
        state,
        {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "question": question,
            "stream": False,
            "cached": False,
            "model": winner.model_name if winner else None,
            "cost_usd": total_request_cost,
            "status": "ok" if winner else "error",
        },
    )


async def _run_streaming_hedged(
    state: ServiceState,
    question: str,
    winner_ready: asyncio.Future[tuple[str, asyncio.Queue[Optional[str]]]],
) -> None:
    first_cfg = state.settings.first_model
    second_cfg = state.settings.second_model
    hedge_delay = state.settings.hedge_delay

    winner_lock = asyncio.Lock()
    winner_claimed = False
    winner_model_name: Optional[str] = None
    winner_result: Optional[ModelResult] = None
    chunk_queue: asyncio.Queue[Optional[str]] = asyncio.Queue()
    first_answer_event = asyncio.Event()

    async def consume_stream(model_cfg: ModelConfig) -> ModelResult:
        nonlocal winner_claimed, winner_model_name, winner_result
        chunks_text: list[str] = []
        last_usage: Any = None
        last_finish_reason: Any = None
        is_winner = False
        err: Optional[Exception] = None

        try:
            stream = await state.client.aio.models.generate_content_stream(
                model=model_cfg.name,
                contents=question,
            )
            async for chunk in stream:
                if getattr(chunk, "usage_metadata", None) is not None:
                    last_usage = chunk.usage_metadata
                fr = _extract_finish_reason(chunk)
                if fr is not None:
                    last_finish_reason = fr
                text = getattr(chunk, "text", None)
                if text:
                    chunks_text.append(text)
                    if not is_winner and not winner_claimed:
                        async with winner_lock:
                            if not winner_claimed:
                                winner_claimed = True
                                is_winner = True
                                winner_model_name = model_cfg.name
                                first_answer_event.set()
                                if not winner_ready.done():
                                    winner_ready.set_result(
                                        (model_cfg.name, chunk_queue)
                                    )
                    if is_winner:
                        await chunk_queue.put(text)
        except Exception as exc:
            err = exc
        finally:
            cost = _compute_cost(last_usage, model_cfg)
            state.total_cost_usd += cost
            if is_winner:
                await chunk_queue.put(None)

        full_text = "".join(chunks_text) if chunks_text else None
        res = ModelResult(
            model_name=model_cfg.name,
            text=full_text,
            finish_reason=last_finish_reason,
            cost_usd=cost,
            error=err,
        )
        if is_winner:
            winner_result = res
        return res

    t1 = asyncio.create_task(consume_stream(first_cfg))
    t2: Optional[asyncio.Task[ModelResult]] = None

    # Wait up to hedge_delay for either first_answer_event OR t1 completing early (e.g. failed/blocked)
    event_waiter = asyncio.create_task(first_answer_event.wait())
    done, _ = await asyncio.wait(
        {event_waiter, t1},
        timeout=hedge_delay,
        return_when=asyncio.FIRST_COMPLETED,
    )
    if not event_waiter.done():
        event_waiter.cancel()

    if not first_answer_event.is_set():
        # Either t1 finished without producing text, or 2s elapsed without text
        t2 = asyncio.create_task(consume_stream(second_cfg))

    all_tasks = [t for t in (t1, t2) if t is not None]
    results = await asyncio.gather(*all_tasks)

    if not winner_ready.done():
        winner_ready.set_exception(
            HTTPException(status_code=502, detail="All models failed to answer")
        )

    if winner_result and winner_result.is_cacheable and winner_result.text is not None:
        _set_cached(state, question, winner_result.text)

    total_request_cost = sum(r.cost_usd for r in results)
    await _write_log_line(
        state,
        {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "question": question,
            "stream": True,
            "cached": False,
            "model": winner_model_name,
            "cost_usd": total_request_cost,
            "status": "ok" if winner_model_name else "error",
        },
    )


def create_app(
    settings: Optional[Settings] = None,
    client: Any = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        resolved_settings = settings or Settings.from_env()
        resolved_client = client if client is not None else genai.Client()
        app.state.service = ServiceState(
            settings=resolved_settings,
            client=resolved_client,
        )
        try:
            yield
        finally:
            pending = list(app.state.service.background_tasks)
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)

    app = FastAPI(lifespan=lifespan)

    def _get_state() -> ServiceState:
        return app.state.service

    @app.post("/ask")
    async def ask(req: AskRequest):
        state = _get_state()
        cached_answer = _get_cached(state, req.question)

        if cached_answer is not None:
            await _write_log_line(
                state,
                {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "question": req.question,
                    "stream": req.stream,
                    "cached": True,
                    "model": None,
                    "cost_usd": 0.0,
                    "status": "ok",
                },
            )
            if req.stream:

                async def cached_stream() -> AsyncIterator[str]:
                    yield f"data: {json.dumps({'text': cached_answer})}\n\n"
                    yield "data: [DONE]\n\n"

                return StreamingResponse(
                    cached_stream(),
                    media_type="text/event-stream",
                    headers={"Cache-Control": "no-cache"},
                )
            return {"answer": cached_answer}

        loop = asyncio.get_running_loop()

        if req.stream:
            winner_ready: asyncio.Future[tuple[str, asyncio.Queue[Optional[str]]]] = (
                loop.create_future()
            )
            winner_ready.add_done_callback(
                lambda f: f.exception() if not f.cancelled() else None
            )
            coord_task = asyncio.create_task(
                _run_streaming_hedged(state, req.question, winner_ready)
            )
            _track_task(state, coord_task)

            _, chunk_queue = await asyncio.shield(winner_ready)

            async def sse_generator() -> AsyncIterator[str]:
                while True:
                    piece = await chunk_queue.get()
                    if piece is None:
                        break
                    yield f"data: {json.dumps({'text': piece})}\n\n"
                yield "data: [DONE]\n\n"

            return StreamingResponse(
                sse_generator(),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache"},
            )

        winner_future: asyncio.Future[ModelResult] = loop.create_future()
        winner_future.add_done_callback(
            lambda f: f.exception() if not f.cancelled() else None
        )
        coord_task = asyncio.create_task(
            _run_non_streaming_hedged(state, req.question, winner_future)
        )
        _track_task(state, coord_task)

        winner = await asyncio.shield(winner_future)
        return {"answer": winner.text}

    @app.get("/stats")
    async def stats():
        state = _get_state()
        return {"total_cost_usd": state.total_cost_usd}

    return app


app = create_app()
