from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from google import genai
from pydantic import BaseModel

HEDGE_DELAY_SECONDS = 2.0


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


def get_settings() -> Settings:
    return Settings(
        first_model=os.environ.get("FIRST_MODEL", "gemini-2.5-flash"),
        second_model=os.environ.get("SECOND_MODEL", "gemini-2.5-pro"),
        first_price_in=float(os.environ.get("FIRST_PRICE_IN", "0") or "0"),
        first_price_out=float(os.environ.get("FIRST_PRICE_OUT", "0") or "0"),
        second_price_in=float(os.environ.get("SECOND_PRICE_IN", "0") or "0"),
        second_price_out=float(os.environ.get("SECOND_PRICE_OUT", "0") or "0"),
        cache_seconds=float(os.environ.get("CACHE_SECONDS", "3600") or "3600"),
        log_file=os.environ.get("LOG_FILE", "requests.jsonl"),
    )


@dataclass
class CacheEntry:
    answer: str
    expires_at: float


@dataclass
class ModelResult:
    model: str
    text: str | None
    cost_usd: float
    should_cache: bool
    error: str | None = None


def calculate_cost(usage_metadata: Any, price_in: float, price_out: float) -> float:
    if usage_metadata is None:
        return 0.0
    in_tokens = getattr(usage_metadata, "prompt_token_count", None) or 0
    out_tokens = getattr(usage_metadata, "candidates_token_count", None) or 0
    return (in_tokens * price_in + out_tokens * price_out) / 1_000_000.0


def _is_cut_off(finish_reason: Any) -> bool:
    if finish_reason is None:
        return False
    reason_str = str(finish_reason)
    return reason_str not in ("STOP", "FinishReason.STOP")


def _extract_response_text(response: Any) -> tuple[str | None, Any, bool]:
    """Return (text, finish_reason, is_blocked) from a GenerateContentResponse."""
    prompt_feedback = getattr(response, "prompt_feedback", None)
    if prompt_feedback is not None and getattr(prompt_feedback, "block_reason", None) is not None:
        return None, None, True

    candidates = getattr(response, "candidates", None)
    finish_reason = None
    if candidates:
        finish_reason = getattr(candidates[0], "finish_reason", None)

    text = None
    try:
        text = response.text
    except Exception:
        text = None

    if text is None and candidates:
        content = getattr(candidates[0], "content", None)
        parts = getattr(content, "parts", None) if content is not None else None
        if parts:
            pieces = [getattr(p, "text", None) for p in parts]
            joined = "".join(p for p in pieces if p)
            if joined:
                text = joined

    if text is None or text == "":
        return None, finish_reason, False

    return text, finish_reason, False


class ServiceState:
    def __init__(self, client: genai.Client | None = None, hedge_delay: float = HEDGE_DELAY_SECONDS) -> None:
        self._client = client
        self.hedge_delay = hedge_delay
        self.cache: dict[str, CacheEntry] = {}
        self.total_cost_usd: float = 0.0
        self._cost_lock = threading.Lock()
        self._log_lock = threading.Lock()
        self.pending_tasks: set[asyncio.Task[Any]] = set()

    def get_client(self) -> genai.Client:
        if self._client is None:
            self._client = genai.Client()
        return self._client

    def add_cost(self, amount: float) -> None:
        if amount:
            with self._cost_lock:
                self.total_cost_usd += amount

    def track_task(self, task: asyncio.Task[Any]) -> asyncio.Task[Any]:
        self.pending_tasks.add(task)
        task.add_done_callback(self.pending_tasks.discard)
        return task

    def get_cached(self, question: str, cache_seconds: float) -> str | None:
        if cache_seconds <= 0:
            return None
        entry = self.cache.get(question)
        if entry is not None and time.monotonic() < entry.expires_at:
            return entry.answer
        return None

    def set_cached(self, question: str, answer: str, cache_seconds: float) -> None:
        if cache_seconds <= 0:
            return
        self.cache[question] = CacheEntry(
            answer=answer,
            expires_at=time.monotonic() + cache_seconds,
        )

    def write_log(self, log_file: str, record: dict[str, Any]) -> None:
        if not log_file:
            return
        path = Path(log_file)
        line = json.dumps(record, ensure_ascii=False) + "\n"
        with self._log_lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write(line)


async def _call_non_stream(
    state: ServiceState,
    model: str,
    price_in: float,
    price_out: float,
    question: str,
) -> ModelResult:
    cost = 0.0
    try:
        client = state.get_client()
        response = await client.aio.models.generate_content(
            model=model,
            contents=question,
        )
        usage = getattr(response, "usage_metadata", None)
        cost = calculate_cost(usage, price_in, price_out)
        state.add_cost(cost)

        text, finish_reason, is_blocked = _extract_response_text(response)
        if is_blocked or text is None:
            return ModelResult(
                model=model,
                text=None,
                cost_usd=cost,
                should_cache=False,
                error="blocked_or_empty",
            )
        should_cache = not _is_cut_off(finish_reason)
        return ModelResult(
            model=model,
            text=text,
            cost_usd=cost,
            should_cache=should_cache,
        )
    except Exception as exc:
        return ModelResult(
            model=model,
            text=None,
            cost_usd=cost,
            should_cache=False,
            error=str(exc),
        )


@dataclass
class StreamWorker:
    model: str
    task: asyncio.Task[ModelResult]
    queue: asyncio.Queue[tuple[str, Any]]
    first_chunk_event: asyncio.Event


async def _run_stream_worker(
    state: ServiceState,
    model: str,
    price_in: float,
    price_out: float,
    question: str,
    queue: asyncio.Queue[tuple[str, Any]],
    first_chunk_event: asyncio.Event,
) -> ModelResult:
    latest_usage: Any = None
    last_finish_reason: Any = None
    full_parts: list[str] = []
    error_msg: str | None = None
    saw_block = False

    try:
        client = state.get_client()
        stream = await client.aio.models.generate_content_stream(
            model=model,
            contents=question,
        )
        async for chunk in stream:
            usage = getattr(chunk, "usage_metadata", None)
            if usage is not None:
                latest_usage = usage

            prompt_feedback = getattr(chunk, "prompt_feedback", None)
            if prompt_feedback is not None and getattr(prompt_feedback, "block_reason", None) is not None:
                saw_block = True

            candidates = getattr(chunk, "candidates", None)
            if candidates:
                fr = getattr(candidates[0], "finish_reason", None)
                if fr is not None:
                    last_finish_reason = fr

            text, _, is_blocked = _extract_response_text(chunk)
            if is_blocked:
                saw_block = True
            if text:
                full_parts.append(text)
                await queue.put(("chunk", text))
                first_chunk_event.set()
    except Exception as exc:
        error_msg = str(exc)
    finally:
        cost = calculate_cost(latest_usage, price_in, price_out)
        state.add_cost(cost)
        first_chunk_event.set()

        full_text = "".join(full_parts) if full_parts else None
        if error_msg is not None or (saw_block and not full_text) or not full_text:
            result = ModelResult(
                model=model,
                text=full_text,
                cost_usd=cost,
                should_cache=False,
                error=error_msg or ("blocked_or_empty" if not full_text else None),
            )
        else:
            result = ModelResult(
                model=model,
                text=full_text,
                cost_usd=cost,
                should_cache=not _is_cut_off(last_finish_reason),
            )
        await queue.put(("done", result))

    return result


def _start_stream_worker(
    state: ServiceState,
    model: str,
    price_in: float,
    price_out: float,
    question: str,
) -> StreamWorker:
    queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
    first_chunk_event = asyncio.Event()
    task = state.track_task(
        asyncio.create_task(
            _run_stream_worker(state, model, price_in, price_out, question, queue, first_chunk_event)
        )
    )
    return StreamWorker(model=model, task=task, queue=queue, first_chunk_event=first_chunk_event)


def _build_log_record(
    question: str,
    stream: bool,
    cached: bool,
    cost_usd: float,
    model: str | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    record: dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "question": question,
        "stream": stream,
        "cached": cached,
        "cost_usd": cost_usd,
    }
    if model is not None:
        record["model"] = model
    if error is not None:
        record["error"] = error
    return record


async def _finalize_in_background(
    state: ServiceState,
    settings: Settings,
    question: str,
    stream: bool,
    tasks: list[asyncio.Task[ModelResult]],
    winning_model: str | None = None,
) -> None:
    results = await asyncio.gather(*tasks, return_exceptions=True)
    total_req_cost = 0.0
    for r in results:
        if isinstance(r, ModelResult):
            total_req_cost += r.cost_usd
    state.write_log(
        settings.log_file,
        _build_log_record(
            question=question,
            stream=stream,
            cached=False,
            cost_usd=total_req_cost,
            model=winning_model,
        ),
    )


def create_app(
    client: genai.Client | None = None,
    hedge_delay: float = HEDGE_DELAY_SECONDS,
) -> FastAPI:
    state = ServiceState(client=client, hedge_delay=hedge_delay)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        if state.pending_tasks:
            await asyncio.gather(*list(state.pending_tasks), return_exceptions=True)

    app = FastAPI(lifespan=lifespan)
    app.state.service = state

    @app.post("/ask")
    async def ask(req: AskRequest) -> Any:
        settings = get_settings()

        cached_answer = state.get_cached(req.question, settings.cache_seconds)
        if cached_answer is not None:
            state.write_log(
                settings.log_file,
                _build_log_record(
                    question=req.question,
                    stream=req.stream,
                    cached=True,
                    cost_usd=0.0,
                ),
            )
            if req.stream:
                async def cached_sse() -> AsyncIterator[str]:
                    yield f"data: {json.dumps({'text': cached_answer})}\n\n"
                    yield "data: [DONE]\n\n"

                return StreamingResponse(
                    cached_sse(),
                    media_type="text/event-stream",
                    headers={"Cache-Control": "no-cache"},
                )
            return {"answer": cached_answer}

        if not req.stream:
            return await _handle_non_stream(state, settings, req.question)

        return _handle_stream(state, settings, req.question)

    @app.get("/stats")
    async def stats() -> dict[str, float]:
        with state._cost_lock:
            return {"total_cost_usd": state.total_cost_usd}

    return app


async def _handle_non_stream(
    state: ServiceState,
    settings: Settings,
    question: str,
) -> dict[str, str]:
    task1 = state.track_task(
        asyncio.create_task(
            _call_non_stream(
                state,
                settings.first_model,
                settings.first_price_in,
                settings.first_price_out,
                question,
            )
        )
    )
    started_tasks: list[asyncio.Task[ModelResult]] = [task1]

    done, _ = await asyncio.wait({task1}, timeout=state.hedge_delay)

    winner: ModelResult | None = None
    if task1 in done:
        res1 = task1.result()
        if res1.text is not None:
            winner = res1

    if winner is None:
        task2 = state.track_task(
            asyncio.create_task(
                _call_non_stream(
                    state,
                    settings.second_model,
                    settings.second_price_in,
                    settings.second_price_out,
                    question,
                )
            )
        )
        started_tasks.append(task2)

        pending: set[asyncio.Task[ModelResult]] = set()
        if not task1.done():
            pending.add(task1)
        pending.add(task2)

        while pending and winner is None:
            just_done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
            for t in just_done:
                res = t.result()
                if res.text is not None and winner is None:
                    winner = res

    finished_cost = sum(t.result().cost_usd for t in started_tasks if t.done() and not t.cancelled())
    state.write_log(
        settings.log_file,
        _build_log_record(
            question=question,
            stream=False,
            cached=False,
            cost_usd=finished_cost,
            model=winner.model if winner else None,
            error=None if winner else "all_models_failed",
        ),
    )

    if winner is None or winner.text is None:
        raise HTTPException(status_code=502, detail="Both models failed to produce an answer")

    if winner.should_cache:
        state.set_cached(question, winner.text, settings.cache_seconds)

    return {"answer": winner.text}


def _handle_stream(
    state: ServiceState,
    settings: Settings,
    question: str,
) -> StreamingResponse:
    worker1 = _start_stream_worker(
        state,
        settings.first_model,
        settings.first_price_in,
        settings.first_price_out,
        question,
    )
    started_tasks: list[asyncio.Task[ModelResult]] = [worker1.task]

    async def event_stream() -> AsyncIterator[str]:
        logged = False
        winner_worker: StreamWorker | None = None
        buffered_chunks: list[str] = []

        try:
            # Wait up to hedge_delay for worker1 to produce its first chunk or finish.
            try:
                await asyncio.wait_for(worker1.first_chunk_event.wait(), timeout=state.hedge_delay)
            except asyncio.TimeoutError:
                pass

            # Check if worker1 already has a chunk or failed.
            workers: list[StreamWorker] = [worker1]
            need_second = False
            if worker1.queue.empty() and not worker1.task.done():
                # Timeout elapsed and nothing came back yet.
                need_second = True
            elif worker1.task.done():
                # Worker1 finished; check if it yielded any chunk.
                res1 = worker1.task.result()
                if res1.text is None:
                    need_second = True

            if need_second:
                worker2 = _start_stream_worker(
                    state,
                    settings.second_model,
                    settings.second_price_in,
                    settings.second_price_out,
                    question,
                )
                started_tasks.append(worker2.task)
                workers.append(worker2)

            # Race workers until one yields a chunk, or all finish without text.
            active_workers = list(workers)
            while winner_worker is None and active_workers:
                # Drain any already-available items first.
                for w in list(active_workers):
                    while not w.queue.empty():
                        kind, payload = w.queue.get_nowait()
                        if kind == "chunk":
                            winner_worker = w
                            buffered_chunks.append(payload)
                            break
                        elif kind == "done":
                            active_workers.remove(w)
                            break
                    if winner_worker is not None:
                        break

                if winner_worker is not None or not active_workers:
                    break

                wait_tasks = [
                    asyncio.create_task(w.first_chunk_event.wait())
                    for w in active_workers
                ]
                try:
                    await asyncio.wait(wait_tasks, return_when=asyncio.FIRST_COMPLETED)
                finally:
                    for wt in wait_tasks:
                        if not wt.done():
                            wt.cancel()

            if winner_worker is None:
                # Both failed without producing any text.
                finished_cost = sum(
                    t.result().cost_usd for t in started_tasks if t.done() and not t.cancelled()
                )
                state.write_log(
                    settings.log_file,
                    _build_log_record(
                        question=question,
                        stream=True,
                        cached=False,
                        cost_usd=finished_cost,
                        error="all_models_failed",
                    ),
                )
                logged = True
                yield f"data: {json.dumps({'error': 'Both models failed to produce an answer'})}\n\n"
                yield "data: [DONE]\n\n"
                return

            # Stream buffered chunks from winner, then remaining chunks.
            for piece in buffered_chunks:
                yield f"data: {json.dumps({'text': piece})}\n\n"

            winner_result: ModelResult | None = None
            while True:
                kind, payload = await winner_worker.queue.get()
                if kind == "chunk":
                    yield f"data: {json.dumps({'text': payload})}\n\n"
                elif kind == "done":
                    winner_result = payload
                    break

            yield "data: [DONE]\n\n"

            if winner_result is not None and winner_result.should_cache and winner_result.text:
                state.set_cached(question, winner_result.text, settings.cache_seconds)

            finished_cost = sum(
                t.result().cost_usd for t in started_tasks if t.done() and not t.cancelled()
            )
            state.write_log(
                settings.log_file,
                _build_log_record(
                    question=question,
                    stream=True,
                    cached=False,
                    cost_usd=finished_cost,
                    model=winner_worker.model,
                ),
            )
            logged = True
        finally:
            if not logged:
                # Caller disconnected before completion; ensure model tasks finish and log is written.
                state.track_task(
                    asyncio.create_task(
                        _finalize_in_background(
                            state=state,
                            settings=settings,
                            question=question,
                            stream=True,
                            tasks=started_tasks,
                            winning_model=winner_worker.model if winner_worker else None,
                        )
                    )
                )

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache"},
    )


app = create_app()
