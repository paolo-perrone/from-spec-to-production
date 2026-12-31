from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from google import genai
from google.genai import types
from pydantic import BaseModel


COMPLETE_FINISH_REASONS = {
    None,
    "STOP",
    "FINISH_REASON_UNSPECIFIED",
    types.FinishReason.STOP,
    types.FinishReason.FINISH_REASON_UNSPECIFIED,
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
    hedge_delay_seconds: float = 2.0

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            first_model=os.environ.get("FIRST_MODEL", "gemini-2.5-flash"),
            second_model=os.environ.get("SECOND_MODEL", "gemini-2.5-pro"),
            first_price_in=float(os.environ.get("FIRST_PRICE_IN", "0")),
            first_price_out=float(os.environ.get("FIRST_PRICE_OUT", "0")),
            second_price_in=float(os.environ.get("SECOND_PRICE_IN", "0")),
            second_price_out=float(os.environ.get("SECOND_PRICE_OUT", "0")),
            cache_seconds=float(os.environ.get("CACHE_SECONDS", "3600")),
            log_file=os.environ.get("LOG_FILE", "requests.jsonl"),
        )


@dataclass
class CacheEntry:
    answer: str
    expires_at: float


@dataclass
class ModelCallResult:
    ok: bool
    answer: str = ""
    is_complete: bool = False
    cost_usd: float = 0.0
    model: str = ""
    error: Optional[str] = None


def calculate_cost(usage_metadata: Any, price_in: float, price_out: float) -> float:
    if usage_metadata is None:
        return 0.0
    in_tokens = getattr(usage_metadata, "prompt_token_count", None) or 0
    cand_tokens = getattr(usage_metadata, "candidates_token_count", None) or 0
    thought_tokens = getattr(usage_metadata, "thoughts_token_count", None) or 0
    out_tokens = cand_tokens + thought_tokens
    return (in_tokens * price_in + out_tokens * price_out) / 1_000_000.0


def is_prompt_blocked(response: Any) -> bool:
    prompt_feedback = getattr(response, "prompt_feedback", None)
    if prompt_feedback is None:
        return False
    return getattr(prompt_feedback, "block_reason", None) is not None


def get_finish_reason(response: Any) -> Any:
    candidates = getattr(response, "candidates", None)
    if not candidates:
        return None
    return getattr(candidates[0], "finish_reason", None)


def is_finish_reason_complete(finish_reason: Any) -> bool:
    if finish_reason in COMPLETE_FINISH_REASONS:
        return True
    val = getattr(finish_reason, "value", finish_reason)
    return val in ("STOP", "FINISH_REASON_UNSPECIFIED", None)


def extract_text(response: Any) -> Optional[str]:
    try:
        return response.text
    except Exception:
        return None


class AnswerService:
    def __init__(self, settings: Settings, client: Optional[Any] = None) -> None:
        self.settings = settings
        self._client = client
        self.cache: dict[str, CacheEntry] = {}
        self.total_cost_usd: float = 0.0
        self._log_lock = threading.Lock()
        self.background_tasks: set[asyncio.Task[Any]] = set()

    @property
    def client(self) -> Any:
        if self._client is None:
            self._client = genai.Client()
        return self._client

    def track_task(self, task: asyncio.Task[Any]) -> asyncio.Task[Any]:
        self.background_tasks.add(task)
        task.add_done_callback(self.background_tasks.discard)
        return task

    def add_cost(self, cost: float) -> None:
        if cost:
            self.total_cost_usd += cost

    def log_request(
        self,
        *,
        question: str,
        cost_usd: float,
        model: Optional[str],
        cached: bool,
        stream: bool,
        status: str,
    ) -> None:
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "question": question,
            "model": model,
            "cached": cached,
            "stream": stream,
            "status": status,
            "cost_usd": float(cost_usd),
        }
        line = json.dumps(record) + "\n"
        log_path = self.settings.log_file
        parent = os.path.dirname(log_path)
        with self._log_lock:
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(line)
                f.flush()

    def get_cached(self, question: str) -> Optional[str]:
        entry = self.cache.get(question)
        if entry is None:
            return None
        if time.monotonic() < entry.expires_at:
            return entry.answer
        self.cache.pop(question, None)
        return None

    def set_cached(self, question: str, answer: str) -> None:
        if self.settings.cache_seconds <= 0:
            return
        self.cache[question] = CacheEntry(
            answer=answer,
            expires_at=time.monotonic() + self.settings.cache_seconds,
        )

    async def _call_non_streaming(
        self, question: str, model_name: str, price_in: float, price_out: float
    ) -> ModelCallResult:
        try:
            response = await asyncio.to_thread(
                self.client.models.generate_content,
                model=model_name,
                contents=question,
            )
        except Exception as exc:
            return ModelCallResult(ok=False, model=model_name, error=str(exc))

        cost = calculate_cost(
            getattr(response, "usage_metadata", None), price_in, price_out
        )
        self.add_cost(cost)

        if is_prompt_blocked(response):
            return ModelCallResult(
                ok=False, cost_usd=cost, model=model_name, error="prompt_blocked"
            )

        text = extract_text(response)
        if text is None:
            return ModelCallResult(
                ok=False, cost_usd=cost, model=model_name, error="empty_response"
            )

        finish_reason = get_finish_reason(response)
        return ModelCallResult(
            ok=True,
            answer=text,
            is_complete=is_finish_reason_complete(finish_reason),
            cost_usd=cost,
            model=model_name,
        )

    async def ask_non_streaming(self, question: str) -> str:
        cached = self.get_cached(question)
        if cached is not None:
            self.log_request(
                question=question,
                cost_usd=0.0,
                model=None,
                cached=True,
                stream=False,
                status="ok",
            )
            return cached

        s = self.settings
        task1 = self.track_task(
            asyncio.create_task(
                self._call_non_streaming(
                    question, s.first_model, s.first_price_in, s.first_price_out
                )
            )
        )
        started_tasks: list[asyncio.Task[ModelCallResult]] = [task1]
        logged = False

        try:
            done, _ = await asyncio.wait(
                {task1}, timeout=s.hedge_delay_seconds
            )
            if task1 in done:
                res1 = task1.result()
                if res1.ok:
                    if res1.is_complete:
                        self.set_cached(question, res1.answer)
                    self.log_request(
                        question=question,
                        cost_usd=res1.cost_usd,
                        model=res1.model,
                        cached=False,
                        stream=False,
                        status="ok",
                    )
                    logged = True
                    return res1.answer

            if s.second_model:
                task2 = self.track_task(
                    asyncio.create_task(
                        self._call_non_streaming(
                            question,
                            s.second_model,
                            s.second_price_in,
                            s.second_price_out,
                        )
                    )
                )
                started_tasks.append(task2)

            pending: set[asyncio.Task[ModelCallResult]] = {
                t for t in started_tasks if not t.done()
            }

            # Check if task2 (or any) wasn't checked yet, wait for remaining
            while pending:
                done, pending = await asyncio.wait(
                    pending, return_when=asyncio.FIRST_COMPLETED
                )
                for t in done:
                    res = t.result()
                    if res.ok:
                        if res.is_complete:
                            self.set_cached(question, res.answer)
                        total_req_cost = sum(
                            st.result().cost_usd
                            for st in started_tasks
                            if st.done() and not st.cancelled()
                        )
                        self.log_request(
                            question=question,
                            cost_usd=total_req_cost,
                            model=res.model,
                            cached=False,
                            stream=False,
                            status="ok",
                        )
                        logged = True
                        return res.answer

            total_req_cost = sum(
                st.result().cost_usd
                for st in started_tasks
                if st.done() and not st.cancelled()
            )
            self.log_request(
                question=question,
                cost_usd=total_req_cost,
                model=None,
                cached=False,
                stream=False,
                status="error",
            )
            logged = True
            raise HTTPException(
                status_code=502, detail="All models failed to answer"
            )
        except asyncio.CancelledError:
            if not logged:
                self.track_task(
                    asyncio.create_task(
                        self._log_after_tasks(
                            question=question,
                            tasks=started_tasks,
                            stream=False,
                            status="disconnected",
                        )
                    )
                )
            raise

    async def _log_after_tasks(
        self,
        *,
        question: str,
        tasks: list[asyncio.Task[ModelCallResult]],
        stream: bool,
        status: str,
    ) -> None:
        results = await asyncio.gather(*tasks, return_exceptions=True)
        total_req_cost = sum(
            r.cost_usd for r in results if isinstance(r, ModelCallResult)
        )
        self.log_request(
            question=question,
            cost_usd=total_req_cost,
            model=None,
            cached=False,
            stream=stream,
            status=status,
        )

    def _consume_sync_stream(
        self,
        question: str,
        model_name: str,
        loop: asyncio.AbstractEventLoop,
        queue: asyncio.Queue[tuple[str, Any]],
    ) -> None:
        try:
            stream = self.client.models.generate_content_stream(
                model=model_name, contents=question
            )
            for chunk in stream:
                loop.call_soon_threadsafe(queue.put_nowait, ("chunk", chunk))
            loop.call_soon_threadsafe(queue.put_nowait, ("done", None))
        except Exception as exc:
            loop.call_soon_threadsafe(queue.put_nowait, ("error", exc))

    async def ask_streaming(
        self, question: str, request: Request
    ) -> AsyncIterator[str]:
        cached = self.get_cached(question)
        if cached is not None:
            self.log_request(
                question=question,
                cost_usd=0.0,
                model=None,
                cached=True,
                stream=True,
                status="ok",
            )
            yield f"data: {json.dumps({'text': cached})}\n\n"
            yield "data: [DONE]\n\n"
            return

        loop = asyncio.get_running_loop()
        output_queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
        disconnected_event = asyncio.Event()

        coordinator_task = self.track_task(
            asyncio.create_task(
                self._coordinate_streaming(
                    question=question,
                    loop=loop,
                    output_queue=output_queue,
                    disconnected_event=disconnected_event,
                )
            )
        )

        try:
            while True:
                if await request.is_disconnected():
                    disconnected_event.set()
                    break
                try:
                    kind, payload = await asyncio.wait_for(
                        output_queue.get(), timeout=0.2
                    )
                except asyncio.TimeoutError:
                    if coordinator_task.done():
                        break
                    continue

                if kind == "text":
                    yield f"data: {json.dumps({'text': payload})}\n\n"
                elif kind == "done":
                    yield "data: [DONE]\n\n"
                    break
                elif kind == "error":
                    yield f"data: {json.dumps({'error': payload})}\n\n"
                    yield "data: [DONE]\n\n"
                    break
        except asyncio.CancelledError:
            disconnected_event.set()
            raise
        except GeneratorExit:
            disconnected_event.set()
            raise

    async def _coordinate_streaming(
        self,
        *,
        question: str,
        loop: asyncio.AbstractEventLoop,
        output_queue: asyncio.Queue[tuple[str, Any]],
        disconnected_event: asyncio.Event,
    ) -> None:
        s = self.settings
        fc1: asyncio.Future[bool] = loop.create_future()
        fc2: asyncio.Future[bool] = loop.create_future()

        # We also need buffered initial chunks from whichever wins!
        # Let's use per-model queues that _run_stream_model writes to, or
        # better: _run_stream_model buffers its own chunks until winner_future is set?
        # Wait: if winner_future is set right when fc1 or fc2 resolves True,
        # _run_stream_model can check winner_future after yielding control, OR
        # we can have _run_stream_model put into its own list and flush when it wins!
        # Let's check: in _run_stream_model above, fc1.set_result(True) happens BEFORE
        # `if winner_future.done() ...`. Because there's no `await` between
        # `fc1.set_result(True)` and `if winner_future.done()`, winner_future wouldn't
        # be set yet on the very first chunk!
        # Let's fix that cleanly: each model stream writes to its own per_model_queue,
        # and the coordinator forwards from the winning model's queue to output_queue!
        q1: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
        q2: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()

        t1 = self.track_task(
            asyncio.create_task(
                self._run_stream_model_to_queue(
                    question,
                    s.first_model,
                    s.first_price_in,
                    s.first_price_out,
                    fc1,
                    q1,
                )
            )
        )
        started_tasks: list[asyncio.Task[ModelCallResult]] = [t1]
        model_queues: dict[str, asyncio.Queue[tuple[str, Any]]] = {
            s.first_model: q1
        }

        winner_model: Optional[str] = None
        winner_task: Optional[asyncio.Task[ModelCallResult]] = None

        # Wait up to hedge_delay for model 1's first chunk
        try:
            ok1 = await asyncio.wait_for(
                asyncio.shield(fc1), timeout=s.hedge_delay_seconds
            )
            if ok1:
                winner_model = s.first_model
                winner_task = t1
        except asyncio.TimeoutError:
            pass

        if winner_model is None and s.second_model and not disconnected_event.is_set():
            t2 = self.track_task(
                asyncio.create_task(
                    self._run_stream_model_to_queue(
                        question,
                        s.second_model,
                        s.second_price_in,
                        s.second_price_out,
                        fc2,
                        q2,
                    )
                )
            )
            started_tasks.append(t2)
            model_queues[s.second_model] = q2

            pending_fcs: set[asyncio.Future[bool]] = set()
            if not fc1.done():
                pending_fcs.add(fc1)
            if not fc2.done():
                pending_fcs.add(fc2)

            while pending_fcs and winner_model is None:
                done_fcs, pending_fcs = await asyncio.wait(
                    pending_fcs, return_when=asyncio.FIRST_COMPLETED
                )
                for f in done_fcs:
                    if f.result() is True:
                        if f is fc1:
                            winner_model = s.first_model
                            winner_task = t1
                        else:
                            winner_model = s.second_model
                            winner_task = t2
                        break

        if winner_model is None or winner_task is None:
            # Neither model produced a first chunk (or client disconnected before hedge)
            results = await asyncio.gather(*started_tasks, return_exceptions=True)
            total_req_cost = sum(
                r.cost_usd for r in results if isinstance(r, ModelCallResult)
            )
            status = "disconnected" if disconnected_event.is_set() else "error"
            self.log_request(
                question=question,
                cost_usd=total_req_cost,
                model=None,
                cached=False,
                stream=True,
                status=status,
            )
            if not disconnected_event.is_set():
                await output_queue.put(("error", "All models failed to answer"))
            return

        # Forward winning model's queue to output_queue
        win_q = model_queues[winner_model]
        while True:
            kind, payload = await win_q.get()
            if not disconnected_event.is_set():
                await output_queue.put((kind, payload))
            if kind in ("done", "error"):
                break

        winner_res = await winner_task
        if winner_res.is_complete:
            self.set_cached(question, winner_res.answer)

        total_req_cost = sum(
            st.result().cost_usd
            for st in started_tasks
            if st.done() and not st.cancelled()
        )
        status = "disconnected" if disconnected_event.is_set() else (
            "ok" if winner_res.ok else "error"
        )
        self.log_request(
            question=question,
            cost_usd=total_req_cost,
            model=winner_model,
            cached=False,
            stream=True,
            status=status,
        )

    async def _run_stream_model_to_queue(
        self,
        question: str,
        model_name: str,
        price_in: float,
        price_out: float,
        first_chunk_future: asyncio.Future[bool],
        model_queue: asyncio.Queue[tuple[str, Any]],
    ) -> ModelCallResult:
        loop = asyncio.get_running_loop()
        raw_queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()

        worker_task = asyncio.create_task(
            asyncio.to_thread(
                self._consume_sync_stream, question, model_name, loop, raw_queue
            )
        )

        latest_usage: Any = None
        last_finish_reason: Any = None
        parts: list[str] = []
        sent_first_word = False
        had_error = False
        error_msg: Optional[str] = None

        while True:
            kind, payload = await raw_queue.get()
            if kind == "chunk":
                chunk = payload
                usage = getattr(chunk, "usage_metadata", None)
                if usage is not None:
                    latest_usage = usage

                if is_prompt_blocked(chunk):
                    had_error = True
                    error_msg = "prompt_blocked"
                    if not first_chunk_future.done():
                        first_chunk_future.set_result(False)
                    continue

                fr = get_finish_reason(chunk)
                if fr is not None:
                    last_finish_reason = fr

                text = extract_text(chunk)
                if text:
                    parts.append(text)
                    await model_queue.put(("text", text))
                    if not sent_first_word:
                        sent_first_word = True
                        if not first_chunk_future.done():
                            first_chunk_future.set_result(True)
            elif kind == "error":
                had_error = True
                error_msg = str(payload)
                if not first_chunk_future.done():
                    first_chunk_future.set_result(False)
                await model_queue.put(("error", error_msg))
                break
            elif kind == "done":
                if not first_chunk_future.done():
                    first_chunk_future.set_result(False)
                await model_queue.put(("done", None))
                break

        await worker_task

        cost = calculate_cost(latest_usage, price_in, price_out)
        self.add_cost(cost)

        full_text = "".join(parts)
        is_complete = (
            sent_first_word
            and not had_error
            and is_finish_reason_complete(last_finish_reason)
        )
        return ModelCallResult(
            ok=sent_first_word and not had_error,
            answer=full_text,
            is_complete=is_complete,
            cost_usd=cost,
            model=model_name,
            error=error_msg,
        )


def create_app(
    settings: Optional[Settings] = None, client: Optional[Any] = None
) -> FastAPI:
    cfg = settings or Settings.from_env()
    service = AnswerService(cfg, client=client)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        if service.background_tasks:
            await asyncio.gather(
                *list(service.background_tasks), return_exceptions=True
            )

    app = FastAPI(lifespan=lifespan)
    app.state.service = service

    @app.post("/ask")
    async def ask(req: AskRequest, request: Request) -> Any:
        if req.stream:
            return StreamingResponse(
                service.ask_streaming(req.question, request),
                media_type="text/event-stream",
            )
        answer = await service.ask_non_streaming(req.question)
        return {"answer": answer}

    @app.get("/stats")
    async def stats() -> dict[str, float]:
        return {"total_cost_usd": service.total_cost_usd}

    return app


app = create_app()
