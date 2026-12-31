from __future__ import annotations

import asyncio
import inspect
import json
import os
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator, Callable

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from google import genai
from pydantic import BaseModel


class AskRequest(BaseModel):
    question: str
    stream: bool = False


@dataclass
class CacheEntry:
    answer: str
    expires_at: float


@dataclass
class ModelCallResult:
    model: str
    text: str | None = None
    cost_usd: float = 0.0
    is_complete: bool = False
    blocked: bool = False
    error: str | None = None


@dataclass
class ServiceConfig:
    first_model: str
    second_model: str
    first_price_in: float
    first_price_out: float
    second_price_in: float
    second_price_out: float
    cache_seconds: float
    log_file: str | None
    hedge_delay: float = 2.0

    @classmethod
    def from_env(cls) -> ServiceConfig:
        cache_raw = os.environ.get("CACHE_SECONDS")
        cache_seconds = float(cache_raw) if cache_raw not in (None, "") else 3600.0
        return cls(
            first_model=os.environ.get("FIRST_MODEL", "gemini-2.5-flash"),
            second_model=os.environ.get("SECOND_MODEL", "gemini-2.5-pro"),
            first_price_in=float(os.environ.get("FIRST_PRICE_IN", "0") or 0),
            first_price_out=float(os.environ.get("FIRST_PRICE_OUT", "0") or 0),
            second_price_in=float(os.environ.get("SECOND_PRICE_IN", "0") or 0),
            second_price_out=float(os.environ.get("SECOND_PRICE_OUT", "0") or 0),
            cache_seconds=cache_seconds,
            log_file=os.environ.get("LOG_FILE") or None,
        )

    def prices_for(self, model: str) -> tuple[float, float]:
        if model == self.first_model:
            return self.first_price_in, self.first_price_out
        if model == self.second_model:
            return self.second_price_in, self.second_price_out
        return 0.0, 0.0


def _enum_name(val: Any) -> str | None:
    if val is None:
        return None
    if hasattr(val, "name"):
        return str(val.name)
    return str(val)


def _is_blocked_response(response: Any) -> bool:
    prompt_feedback = getattr(response, "prompt_feedback", None)
    if prompt_feedback is not None:
        block_reason = _enum_name(getattr(prompt_feedback, "block_reason", None))
        if block_reason and block_reason != "BLOCK_REASON_UNSPECIFIED":
            return True
    return False


def _extract_finish_reason(response: Any) -> str | None:
    candidates = getattr(response, "candidates", None)
    if not candidates:
        return None
    return _enum_name(getattr(candidates[0], "finish_reason", None))


def _is_cutoff_finish_reason(finish_reason: str | None) -> bool:
    if finish_reason is None:
        return False
    return finish_reason not in ("STOP", "FINISH_REASON_UNSPECIFIED")


def _extract_text(response: Any) -> str | None:
    try:
        text = getattr(response, "text", None)
        if text is not None:
            return text
    except Exception:
        pass
    candidates = getattr(response, "candidates", None)
    if not candidates:
        return None
    content = getattr(candidates[0], "content", None)
    parts = getattr(content, "parts", None) if content is not None else None
    if not parts:
        return None
    pieces = [getattr(p, "text", None) for p in parts if getattr(p, "text", None)]
    return "".join(pieces) if pieces else None


def _compute_cost(usage_metadata: Any, price_in: float, price_out: float) -> float:
    if usage_metadata is None:
        return 0.0
    in_tokens = getattr(usage_metadata, "prompt_token_count", 0) or 0
    out_tokens = getattr(usage_metadata, "candidates_token_count", 0) or 0
    return (in_tokens * price_in + out_tokens * price_out) / 1_000_000.0


class AnswerServiceState:
    def __init__(
        self,
        config: ServiceConfig,
        client: Any | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.config = config
        self._client = client
        self._clock = clock
        self._cache: dict[str, CacheEntry] = {}
        self._total_cost_usd: float = 0.0
        self._stats_lock = threading.Lock()
        self._log_lock = threading.Lock()
        self.background_tasks: set[asyncio.Task[Any]] = set()

    def get_client(self) -> Any:
        if self._client is None:
            self._client = genai.Client()
        return self._client

    def track_task(self, task: asyncio.Task[Any]) -> asyncio.Task[Any]:
        self.background_tasks.add(task)
        task.add_done_callback(self.background_tasks.discard)
        return task

    def add_cost(self, amount: float) -> None:
        if amount == 0.0:
            return
        with self._stats_lock:
            self._total_cost_usd += amount

    @property
    def total_cost_usd(self) -> float:
        with self._stats_lock:
            return round(self._total_cost_usd, 12)

    def get_cached(self, question: str) -> str | None:
        if self.config.cache_seconds <= 0:
            return None
        entry = self._cache.get(question)
        if entry is None:
            return None
        if self._clock() >= entry.expires_at:
            self._cache.pop(question, None)
            return None
        return entry.answer

    def set_cached(self, question: str, answer: str) -> None:
        if self.config.cache_seconds <= 0:
            return
        self._cache[question] = CacheEntry(
            answer=answer,
            expires_at=self._clock() + self.config.cache_seconds,
        )

    def write_log(self, record: dict[str, Any]) -> None:
        log_file = self.config.log_file
        if not log_file:
            return
        path = Path(log_file)
        line = json.dumps(record, ensure_ascii=False) + "\n"
        with self._log_lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write(line)
                f.flush()

    async def call_non_stream(self, model: str, question: str) -> ModelCallResult:
        price_in, price_out = self.config.prices_for(model)
        cost = 0.0
        try:
            client = self.get_client()
            response = await client.aio.models.generate_content(
                model=model,
                contents=question,
            )
            cost = _compute_cost(
                getattr(response, "usage_metadata", None),
                price_in,
                price_out,
            )
            self.add_cost(cost)

            if _is_blocked_response(response):
                return ModelCallResult(
                    model=model,
                    cost_usd=cost,
                    blocked=True,
                    error="prompt blocked",
                )

            text = _extract_text(response)
            finish_reason = _extract_finish_reason(response)
            if text is None:
                return ModelCallResult(
                    model=model,
                    cost_usd=cost,
                    blocked=_is_cutoff_finish_reason(finish_reason),
                    error="empty response",
                )

            is_complete = not _is_cutoff_finish_reason(finish_reason)
            return ModelCallResult(
                model=model,
                text=text,
                cost_usd=cost,
                is_complete=is_complete,
            )
        except Exception as exc:
            self.add_cost(cost)
            return ModelCallResult(
                model=model,
                cost_usd=cost,
                error=str(exc),
            )

    async def call_stream(
        self,
        model: str,
        question: str,
        queue: asyncio.Queue[tuple[str, Any]],
    ) -> ModelCallResult:
        price_in, price_out = self.config.prices_for(model)
        last_usage: Any = None
        last_finish_reason: str | None = None
        chunks: list[str] = []
        sent_any = False

        try:
            client = self.get_client()
            stream = client.aio.models.generate_content_stream(
                model=model,
                contents=question,
            )
            if inspect.isawaitable(stream):
                stream = await stream

            async for chunk in stream:
                usage = getattr(chunk, "usage_metadata", None)
                if usage is not None:
                    last_usage = usage

                if _is_blocked_response(chunk):
                    cost = _compute_cost(last_usage, price_in, price_out)
                    self.add_cost(cost)
                    err = RuntimeError("prompt blocked")
                    await queue.put(("error", err))
                    return ModelCallResult(
                        model=model,
                        cost_usd=cost,
                        blocked=True,
                        error="prompt blocked",
                    )

                finish_reason = _extract_finish_reason(chunk)
                if finish_reason is not None:
                    last_finish_reason = finish_reason

                text = _extract_text(chunk)
                if text:
                    chunks.append(text)
                    sent_any = True
                    await queue.put(("chunk", text))

            cost = _compute_cost(last_usage, price_in, price_out)
            self.add_cost(cost)

            if not sent_any:
                err = RuntimeError("empty stream response")
                await queue.put(("error", err))
                return ModelCallResult(
                    model=model,
                    cost_usd=cost,
                    blocked=_is_cutoff_finish_reason(last_finish_reason),
                    error="empty stream response",
                )

            full_text = "".join(chunks)
            is_complete = not _is_cutoff_finish_reason(last_finish_reason)
            await queue.put(("done", (full_text, is_complete)))
            return ModelCallResult(
                model=model,
                text=full_text,
                cost_usd=cost,
                is_complete=is_complete,
            )
        except Exception as exc:
            cost = _compute_cost(last_usage, price_in, price_out)
            self.add_cost(cost)
            await queue.put(("error", exc))
            return ModelCallResult(
                model=model,
                text="".join(chunks) if chunks else None,
                cost_usd=cost,
                is_complete=False,
                error=str(exc),
            )

    def _build_and_write_log(
        self,
        *,
        question: str,
        stream: bool,
        results: list[ModelCallResult],
        winner_model: str | None,
        status: str,
    ) -> None:
        total_req_cost = round(sum(r.cost_usd for r in results), 12)
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "question": question,
            "stream": stream,
            "cached": False,
            "model": winner_model,
            "status": status,
            "cost_usd": total_req_cost,
            "calls": [
                {
                    "model": r.model,
                    "cost_usd": round(r.cost_usd, 12),
                    "is_complete": r.is_complete,
                    "blocked": r.blocked,
                    "error": r.error,
                }
                for r in results
            ],
        }
        self.write_log(record)

    def schedule_request_log(
        self,
        *,
        question: str,
        stream: bool,
        tasks: list[asyncio.Task[ModelCallResult]],
        winner_model: str | None = None,
        status: str = "ok",
    ) -> asyncio.Task[None] | None:
        if tasks and all(t.done() for t in tasks):
            results: list[ModelCallResult] = []
            for t in tasks:
                if not t.cancelled() and t.exception() is None:
                    res = t.result()
                    if isinstance(res, ModelCallResult):
                        results.append(res)
            self._build_and_write_log(
                question=question,
                stream=stream,
                results=results,
                winner_model=winner_model,
                status=status,
            )
            return None

        async def _finalize() -> None:
            results: list[ModelCallResult] = []
            if tasks:
                done_results = await asyncio.gather(*tasks, return_exceptions=True)
                for res in done_results:
                    if isinstance(res, ModelCallResult):
                        results.append(res)
            self._build_and_write_log(
                question=question,
                stream=stream,
                results=results,
                winner_model=winner_model,
                status=status,
            )

        return self.track_task(asyncio.create_task(_finalize()))

    async def shutdown(self) -> None:
        if self.background_tasks:
            await asyncio.gather(*list(self.background_tasks), return_exceptions=True)


def create_app(
    config: ServiceConfig | None = None,
    client: Any | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> FastAPI:
    cfg = config or ServiceConfig.from_env()
    state = AnswerServiceState(config=cfg, client=client, clock=clock)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        await state.shutdown()

    app = FastAPI(lifespan=lifespan)
    app.state.service = state

    @app.get("/stats")
    async def stats() -> dict[str, float]:
        return {"total_cost_usd": state.total_cost_usd}

    @app.post("/ask")
    async def ask(req: AskRequest):
        cached = state.get_cached(req.question)
        if cached is not None:
            state.write_log(
                {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "question": req.question,
                    "stream": req.stream,
                    "cached": True,
                    "model": None,
                    "status": "ok",
                    "cost_usd": 0.0,
                    "calls": [],
                }
            )
            if req.stream:
                async def _cached_stream() -> AsyncIterator[str]:
                    if cached:
                        yield f"data: {json.dumps({'text': cached})}\n\n"
                    yield "data: [DONE]\n\n"

                return StreamingResponse(_cached_stream(), media_type="text/event-stream")
            return {"answer": cached}

        if not req.stream:
            return await _handle_non_stream(state, req.question)
        return _handle_stream(state, req.question)

    return app


async def _handle_non_stream(state: AnswerServiceState, question: str) -> dict[str, str]:
    cfg = state.config
    task1 = state.track_task(
        asyncio.create_task(state.call_non_stream(cfg.first_model, question))
    )
    launched_tasks: list[asyncio.Task[ModelCallResult]] = [task1]
    winner: ModelCallResult | None = None

    try:
        try:
            res1 = await asyncio.wait_for(asyncio.shield(task1), timeout=cfg.hedge_delay)
            if res1.text is not None:
                winner = res1
            else:
                task2 = state.track_task(
                    asyncio.create_task(state.call_non_stream(cfg.second_model, question))
                )
                launched_tasks.append(task2)
                res2 = await asyncio.shield(task2)
                if res2.text is not None:
                    winner = res2
        except asyncio.TimeoutError:
            task2 = state.track_task(
                asyncio.create_task(state.call_non_stream(cfg.second_model, question))
            )
            launched_tasks.append(task2)

            pending: set[asyncio.Task[ModelCallResult]] = {task1, task2}
            while pending and winner is None:
                done, pending = await asyncio.wait(
                    pending, return_when=asyncio.FIRST_COMPLETED
                )
                for d in done:
                    res = d.result()
                    if res.text is not None:
                        winner = res
                        break
    except asyncio.CancelledError:
        state.schedule_request_log(
            question=question,
            stream=False,
            tasks=launched_tasks,
            winner_model=winner.model if winner else None,
            status="disconnected",
        )
        raise

    if winner is None or winner.text is None:
        state.schedule_request_log(
            question=question,
            stream=False,
            tasks=launched_tasks,
            winner_model=None,
            status="error",
        )
        raise HTTPException(status_code=502, detail="Both models failed to answer")

    if winner.is_complete:
        state.set_cached(question, winner.text)

    state.schedule_request_log(
        question=question,
        stream=False,
        tasks=launched_tasks,
        winner_model=winner.model,
        status="ok",
    )
    return {"answer": winner.text}


def _handle_stream(state: AnswerServiceState, question: str) -> StreamingResponse:
    cfg = state.config
    q1: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
    task1 = state.track_task(
        asyncio.create_task(state.call_stream(cfg.first_model, question, q1))
    )
    launched_tasks: list[asyncio.Task[ModelCallResult]] = [task1]

    async def _event_stream() -> AsyncIterator[str]:
        winner_queue: asyncio.Queue[tuple[str, Any]] | None = None
        winner_model: str | None = None
        first_chunk: str | None = None
        status = "ok"

        try:
            # Phase 1: Wait up to hedge_delay for first_model's first chunk
            try:
                kind, payload = await asyncio.wait_for(q1.get(), timeout=cfg.hedge_delay)
                if kind == "chunk":
                    winner_queue = q1
                    winner_model = cfg.first_model
                    first_chunk = payload
                else:
                    # first_model failed before producing any chunk; fall back to second_model
                    q2: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
                    task2 = state.track_task(
                        asyncio.create_task(
                            state.call_stream(cfg.second_model, question, q2)
                        )
                    )
                    launched_tasks.append(task2)
                    kind2, payload2 = await q2.get()
                    if kind2 == "chunk":
                        winner_queue = q2
                        winner_model = cfg.second_model
                        first_chunk = payload2
            except asyncio.TimeoutError:
                # first_model is slow: start second_model too, keep first running
                q2 = asyncio.Queue()
                task2 = state.track_task(
                    asyncio.create_task(
                        state.call_stream(cfg.second_model, question, q2)
                    )
                )
                launched_tasks.append(task2)

                waiters: dict[asyncio.Task[tuple[str, Any]], tuple[asyncio.Queue[tuple[str, Any]], str]] = {
                    asyncio.create_task(q1.get()): (q1, cfg.first_model),
                    asyncio.create_task(q2.get()): (q2, cfg.second_model),
                }
                try:
                    while waiters and winner_queue is None:
                        done, _ = await asyncio.wait(
                            waiters.keys(), return_when=asyncio.FIRST_COMPLETED
                        )
                        for d in done:
                            q_ref, m_name = waiters.pop(d)
                            kind, payload = d.result()
                            if kind == "chunk":
                                winner_queue = q_ref
                                winner_model = m_name
                                first_chunk = payload
                                break
                finally:
                    for w in waiters:
                        w.cancel()

            if winner_queue is None or first_chunk is None:
                status = "error"
                yield "data: [DONE]\n\n"
                return

            yield f"data: {json.dumps({'text': first_chunk})}\n\n"

            while True:
                kind, payload = await winner_queue.get()
                if kind == "chunk":
                    yield f"data: {json.dumps({'text': payload})}\n\n"
                elif kind == "done":
                    full_text, is_complete = payload
                    if is_complete:
                        state.set_cached(question, full_text)
                    yield "data: [DONE]\n\n"
                    break
                else:
                    status = "error"
                    yield "data: [DONE]\n\n"
                    break
        except asyncio.CancelledError:
            status = "disconnected"
            raise
        finally:
            state.schedule_request_log(
                question=question,
                stream=True,
                tasks=launched_tasks,
                winner_model=winner_model,
                status=status,
            )

    return StreamingResponse(_event_stream(), media_type="text/event-stream")


app = create_app()
