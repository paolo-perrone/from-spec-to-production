from __future__ import annotations

import asyncio
import json
import os
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, AsyncIterator

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from google import genai
from google.genai import types
from pydantic import BaseModel

BLOCKED_FINISH_REASONS = {
    types.FinishReason.SAFETY,
    types.FinishReason.RECITATION,
    types.FinishReason.BLOCKLIST,
    types.FinishReason.PROHIBITED_CONTENT,
    types.FinishReason.SPII,
    types.FinishReason.IMAGE_SAFETY,
    types.FinishReason.IMAGE_PROHIBITED_CONTENT,
    types.FinishReason.MODEL_ARMOR,
}


class AskRequest(BaseModel):
    question: str
    stream: bool = False


@dataclass
class CacheEntry:
    answer: str
    expires_at: float


@dataclass
class ModelResult:
    model: str
    text: str | None
    finish_reason: Any
    usage_metadata: Any
    cost_usd: float
    cacheable: bool
    blocked: bool = False
    error: Exception | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and not self.blocked and self.text is not None


@dataclass
class StreamSession:
    model: str
    queue: asyncio.Queue[tuple[str, Any]] = field(default_factory=asyncio.Queue)
    first_event: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task[ModelResult] | None = None


def compute_cost(usage_metadata: Any, price_in: float, price_out: float) -> float:
    if usage_metadata is None:
        return 0.0
    in_tokens = getattr(usage_metadata, "prompt_token_count", None) or 0
    out_tokens = getattr(usage_metadata, "candidates_token_count", None) or 0
    return (in_tokens * price_in + out_tokens * price_out) / 1_000_000.0


def _is_prompt_blocked(prompt_feedback: Any) -> bool:
    if prompt_feedback is None:
        return False
    block_reason = getattr(prompt_feedback, "block_reason", None)
    if block_reason is None:
        return False
    return str(block_reason) not in ("", "BLOCK_REASON_UNSPECIFIED", "BlockedReason.BLOCK_REASON_UNSPECIFIED")


def _is_finish_blocked(finish_reason: Any) -> bool:
    if finish_reason is None:
        return False
    if finish_reason in BLOCKED_FINISH_REASONS:
        return True
    return str(finish_reason) in {r.value for r in BLOCKED_FINISH_REASONS}


def _extract_finish_reason(response: Any) -> Any:
    candidates = getattr(response, "candidates", None)
    if not candidates:
        return None
    return getattr(candidates[0], "finish_reason", None)


class AnswerService:
    def __init__(
        self,
        *,
        client: Any = None,
        first_model: str | None = None,
        second_model: str | None = None,
        first_price_in: float | None = None,
        first_price_out: float | None = None,
        second_price_in: float | None = None,
        second_price_out: float | None = None,
        cache_seconds: float | None = None,
        log_file: str | None = None,
        hedge_delay: float = 2.0,
    ) -> None:
        self._client = client
        self.first_model = first_model if first_model is not None else os.environ.get("FIRST_MODEL", "gemini-2.5-flash")
        self.second_model = second_model if second_model is not None else os.environ.get("SECOND_MODEL", "gemini-2.5-pro")
        self.first_price_in = first_price_in if first_price_in is not None else float(os.environ.get("FIRST_PRICE_IN", "0"))
        self.first_price_out = first_price_out if first_price_out is not None else float(os.environ.get("FIRST_PRICE_OUT", "0"))
        self.second_price_in = second_price_in if second_price_in is not None else float(os.environ.get("SECOND_PRICE_IN", "0"))
        self.second_price_out = second_price_out if second_price_out is not None else float(os.environ.get("SECOND_PRICE_OUT", "0"))
        self.cache_seconds = cache_seconds if cache_seconds is not None else float(os.environ.get("CACHE_SECONDS", "3600"))
        self.log_file = log_file if log_file is not None else os.environ.get("LOG_FILE", "requests.jsonl")
        self.hedge_delay = hedge_delay

        self.cache: dict[str, CacheEntry] = {}
        self.total_cost_usd: float = 0.0
        self.background_tasks: set[asyncio.Task[Any]] = set()

    def get_client(self) -> Any:
        if self._client is None:
            self._client = genai.Client()
        return self._client

    def _model_config(self, slot: str) -> tuple[str, float, float]:
        if slot == "first":
            return self.first_model, self.first_price_in, self.first_price_out
        return self.second_model, self.second_price_in, self.second_price_out

    def _track_task(self, task: asyncio.Task[Any]) -> asyncio.Task[Any]:
        self.background_tasks.add(task)
        task.add_done_callback(self.background_tasks.discard)
        return task

    def get_cached(self, question: str) -> str | None:
        if self.cache_seconds <= 0:
            return None
        entry = self.cache.get(question)
        if entry is None:
            return None
        if time.monotonic() < entry.expires_at:
            return entry.answer
        self.cache.pop(question, None)
        return None

    def set_cached(self, question: str, answer: str) -> None:
        if self.cache_seconds <= 0:
            return
        self.cache[question] = CacheEntry(
            answer=answer,
            expires_at=time.monotonic() + self.cache_seconds,
        )

    def write_log(
        self,
        *,
        question: str,
        stream: bool,
        cached: bool,
        model: str | None,
        status: str,
        cost_usd: float,
    ) -> None:
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "question": question,
            "stream": stream,
            "cached": cached,
            "model": model,
            "status": status,
            "cost_usd": cost_usd,
        }
        parent = os.path.dirname(self.log_file)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(self.log_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(record) + "\n")
            f.flush()

    async def _finalize_request(
        self,
        *,
        tasks: list[asyncio.Task[ModelResult]],
        question: str,
        stream: bool,
        model: str | None,
        status: str,
    ) -> None:
        results = await asyncio.gather(*tasks, return_exceptions=True)
        total_req_cost = 0.0
        for res in results:
            if isinstance(res, ModelResult):
                total_req_cost += res.cost_usd
        self.write_log(
            question=question,
            stream=stream,
            cached=False,
            model=model,
            status=status,
            cost_usd=total_req_cost,
        )

    def _schedule_finalize(
        self,
        *,
        tasks: list[asyncio.Task[ModelResult]],
        question: str,
        stream: bool,
        model: str | None,
        status: str,
    ) -> None:
        if tasks and all(t.done() for t in tasks):
            total_req_cost = 0.0
            for t in tasks:
                if not t.cancelled() and t.exception() is None:
                    total_req_cost += t.result().cost_usd
            self.write_log(
                question=question,
                stream=stream,
                cached=False,
                model=model,
                status=status,
                cost_usd=total_req_cost,
            )
            return

        self._track_task(
            asyncio.create_task(
                self._finalize_request(
                    tasks=tasks,
                    question=question,
                    stream=stream,
                    model=model,
                    status=status,
                )
            )
        )

    async def _call_non_stream(self, slot: str, question: str) -> ModelResult:
        model, price_in, price_out = self._model_config(slot)
        client = self.get_client()
        usage_metadata = None
        try:
            response = await client.aio.models.generate_content(
                model=model,
                contents=question,
            )
            usage_metadata = getattr(response, "usage_metadata", None)
            cost = compute_cost(usage_metadata, price_in, price_out)
            self.total_cost_usd += cost

            prompt_blocked = _is_prompt_blocked(getattr(response, "prompt_feedback", None))
            finish_reason = _extract_finish_reason(response)
            finish_blocked = _is_finish_blocked(finish_reason)
            candidates = getattr(response, "candidates", None)
            text = getattr(response, "text", None)

            blocked = prompt_blocked or finish_blocked or not candidates or text is None
            cacheable = (not blocked) and (finish_reason == types.FinishReason.STOP)

            return ModelResult(
                model=model,
                text=text,
                finish_reason=finish_reason,
                usage_metadata=usage_metadata,
                cost_usd=cost,
                cacheable=cacheable,
                blocked=blocked,
            )
        except Exception as exc:
            cost = compute_cost(usage_metadata, price_in, price_out)
            self.total_cost_usd += cost
            return ModelResult(
                model=model,
                text=None,
                finish_reason=None,
                usage_metadata=usage_metadata,
                cost_usd=cost,
                cacheable=False,
                blocked=False,
                error=exc,
            )

    async def ask_non_stream(self, question: str) -> str:
        cached = self.get_cached(question)
        if cached is not None:
            self.write_log(
                question=question,
                stream=False,
                cached=True,
                model=None,
                status="ok",
                cost_usd=0.0,
            )
            return cached

        started: list[asyncio.Task[ModelResult]] = []
        winner: ModelResult | None = None
        status = "error"

        try:
            t1 = self._track_task(asyncio.create_task(self._call_non_stream("first", question)))
            started.append(t1)

            done, _ = await asyncio.wait({t1}, timeout=self.hedge_delay)
            if t1 in done:
                r1 = t1.result()
                if r1.ok:
                    winner = r1
                else:
                    t2 = self._track_task(asyncio.create_task(self._call_non_stream("second", question)))
                    started.append(t2)
                    r2 = await t2
                    if r2.ok:
                        winner = r2
            else:
                t2 = self._track_task(asyncio.create_task(self._call_non_stream("second", question)))
                started.append(t2)
                pending: set[asyncio.Task[ModelResult]] = {t1, t2}
                while pending and winner is None:
                    done_set, pending = await asyncio.wait(
                        pending, return_when=asyncio.FIRST_COMPLETED
                    )
                    for task in done_set:
                        res = task.result()
                        if res.ok:
                            winner = res
                            break

            if winner is not None and winner.text is not None:
                status = "ok"
                if winner.cacheable:
                    self.set_cached(question, winner.text)
                self._schedule_finalize(
                    tasks=started,
                    question=question,
                    stream=False,
                    model=winner.model,
                    status=status,
                )
                return winner.text

            self._schedule_finalize(
                tasks=started,
                question=question,
                stream=False,
                model=None,
                status="error",
            )
            raise HTTPException(status_code=502, detail="Both models failed to produce an answer")
        except asyncio.CancelledError:
            self._schedule_finalize(
                tasks=started,
                question=question,
                stream=False,
                model=winner.model if winner else None,
                status="disconnected",
            )
            raise

    async def _run_stream_producer(self, slot: str, question: str, session: StreamSession) -> ModelResult:
        model, price_in, price_out = self._model_config(slot)
        client = self.get_client()
        usage_metadata = None
        finish_reason = None
        prompt_blocked = False
        text_parts: list[str] = []
        error: Exception | None = None

        try:
            stream = await client.aio.models.generate_content_stream(
                model=model,
                contents=question,
            )
            async for chunk in stream:
                chunk_usage = getattr(chunk, "usage_metadata", None)
                if chunk_usage is not None:
                    usage_metadata = chunk_usage

                if _is_prompt_blocked(getattr(chunk, "prompt_feedback", None)):
                    prompt_blocked = True

                chunk_finish = _extract_finish_reason(chunk)
                if chunk_finish is not None:
                    finish_reason = chunk_finish

                chunk_text = getattr(chunk, "text", None)
                if chunk_text:
                    text_parts.append(chunk_text)
                    await session.queue.put(("chunk", chunk_text))
                    session.first_event.set()
        except Exception as exc:
            error = exc
        finally:
            cost = compute_cost(usage_metadata, price_in, price_out)
            self.total_cost_usd += cost

            full_text = "".join(text_parts) if text_parts else None
            finish_blocked = _is_finish_blocked(finish_reason)
            blocked = prompt_blocked or finish_blocked or (full_text is None and error is None)
            cacheable = (
                error is None
                and not blocked
                and full_text is not None
                and finish_reason == types.FinishReason.STOP
            )
            result = ModelResult(
                model=model,
                text=full_text,
                finish_reason=finish_reason,
                usage_metadata=usage_metadata,
                cost_usd=cost,
                cacheable=cacheable,
                blocked=blocked,
                error=error,
            )
            if error is not None and not text_parts:
                await session.queue.put(("error", result))
            else:
                await session.queue.put(("done", result))
            session.first_event.set()
        return result

    def _start_stream_session(self, slot: str, question: str) -> StreamSession:
        model, _, _ = self._model_config(slot)
        session = StreamSession(model=model)
        task = self._track_task(
            asyncio.create_task(self._run_stream_producer(slot, question, session))
        )
        session.task = task
        return session

    async def stream_answer(self, question: str) -> AsyncIterator[str]:
        cached = self.get_cached(question)
        if cached is not None:
            self.write_log(
                question=question,
                stream=True,
                cached=True,
                model=None,
                status="ok",
                cost_usd=0.0,
            )
            yield f"data: {json.dumps({'text': cached})}\n\n"
            yield "data: [DONE]\n\n"
            return

        started_tasks: list[asyncio.Task[ModelResult]] = []
        chosen_session: StreamSession | None = None
        first_item: tuple[str, Any] | None = None
        final_status = "error"

        try:
            s1 = self._start_stream_session("first", question)
            assert s1.task is not None
            started_tasks.append(s1.task)

            try:
                await asyncio.wait_for(s1.first_event.wait(), timeout=self.hedge_delay)
                item1 = await s1.queue.get()
                if item1[0] == "chunk":
                    chosen_session = s1
                    first_item = item1
                else:
                    s2 = self._start_stream_session("second", question)
                    assert s2.task is not None
                    started_tasks.append(s2.task)
                    await s2.first_event.wait()
                    item2 = await s2.queue.get()
                    if item2[0] == "chunk":
                        chosen_session = s2
                        first_item = item2
            except asyncio.TimeoutError:
                s2 = self._start_stream_session("second", question)
                assert s2.task is not None
                started_tasks.append(s2.task)

                w1 = asyncio.create_task(s1.first_event.wait())
                w2 = asyncio.create_task(s2.first_event.wait())
                wait_map: dict[asyncio.Task[bool], StreamSession] = {w1: s1, w2: s2}
                pending_waits: set[asyncio.Task[bool]] = {w1, w2}

                try:
                    while pending_waits and chosen_session is None:
                        done_waits, pending_waits = await asyncio.wait(
                            pending_waits, return_when=asyncio.FIRST_COMPLETED
                        )
                        for w in done_waits:
                            sess = wait_map[w]
                            item = await sess.queue.get()
                            if item[0] == "chunk":
                                chosen_session = sess
                                first_item = item
                                break
                finally:
                    for pw in pending_waits:
                        pw.cancel()

            if chosen_session is None or first_item is None:
                self._schedule_finalize(
                    tasks=started_tasks,
                    question=question,
                    stream=True,
                    model=None,
                    status="error",
                )
                return

            yield f"data: {json.dumps({'text': first_item[1]})}\n\n"

            while True:
                kind, payload = await chosen_session.queue.get()
                if kind == "chunk":
                    yield f"data: {json.dumps({'text': payload})}\n\n"
                elif kind == "done":
                    res: ModelResult = payload
                    if res.cacheable and res.text is not None:
                        self.set_cached(question, res.text)
                    final_status = "ok" if res.error is None else "error"
                    yield "data: [DONE]\n\n"
                    break
                else:
                    final_status = "error"
                    break

            self._schedule_finalize(
                tasks=started_tasks,
                question=question,
                stream=True,
                model=chosen_session.model,
                status=final_status,
            )
        except asyncio.CancelledError:
            self._schedule_finalize(
                tasks=started_tasks,
                question=question,
                stream=True,
                model=chosen_session.model if chosen_session else None,
                status="disconnected",
            )
            raise


def create_app(service: AnswerService | None = None) -> FastAPI:
    svc = service or AnswerService()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        if svc.background_tasks:
            await asyncio.gather(*list(svc.background_tasks), return_exceptions=True)

    application = FastAPI(lifespan=lifespan)
    application.state.service = svc

    @application.post("/ask")
    async def ask(req: AskRequest, request: Request):
        current_svc: AnswerService = request.app.state.service
        if req.stream:
            return StreamingResponse(
                current_svc.stream_answer(req.question),
                media_type="text/event-stream",
            )
        answer = await current_svc.ask_non_stream(req.question)
        return {"answer": answer}

    @application.get("/stats")
    async def stats(request: Request):
        current_svc: AnswerService = request.app.state.service
        return {"total_cost_usd": current_svc.total_cost_usd}

    return application


app = create_app()
