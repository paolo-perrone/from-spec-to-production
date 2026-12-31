import asyncio
import json
import os
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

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
class ModelResult:
    model: str
    text: str | None = None
    cost_usd: float = 0.0
    cacheable: bool = False
    succeeded: bool = False


@dataclass
class StreamState:
    model: str
    first_output_event: asyncio.Event = field(default_factory=asyncio.Event)
    chunk_queue: asyncio.Queue[str | None] = field(default_factory=asyncio.Queue)
    chunks: list[str] = field(default_factory=list)
    cost_usd: float = 0.0
    cacheable: bool = True
    succeeded: bool = False
    failed: bool = False


def _finish_reason_name(reason: Any) -> str | None:
    if reason is None:
        return None
    name = getattr(reason, "name", None)
    if name is not None:
        return str(name)
    return str(reason)


def _is_prompt_blocked(response: Any) -> bool:
    feedback = getattr(response, "prompt_feedback", None)
    if feedback is None:
        return False
    block_reason = getattr(feedback, "block_reason", None)
    if block_reason is None:
        return False
    name = _finish_reason_name(block_reason)
    return name not in (None, "BLOCK_REASON_UNSPECIFIED", "")


def _extract_text(response: Any) -> str | None:
    try:
        text = response.text
        if text is not None:
            return text
    except Exception:
        pass
    candidates = getattr(response, "candidates", None) or []
    if not candidates:
        return None
    content = getattr(candidates[0], "content", None)
    parts = getattr(content, "parts", None) or []
    pieces = [getattr(p, "text", None) for p in parts if getattr(p, "text", None) is not None]
    return "".join(pieces) if pieces else None


def _compute_cost(usage: Any, price_in: float, price_out: float) -> float:
    if usage is None:
        return 0.0
    prompt_tokens = getattr(usage, "prompt_token_count", None) or 0
    output_tokens = getattr(usage, "candidates_token_count", None) or 0
    thoughts_tokens = getattr(usage, "thoughts_token_count", None) or 0
    return (
        prompt_tokens * price_in + (output_tokens + thoughts_tokens) * price_out
    ) / 1_000_000.0


def _is_cacheable_finish_reason(reason_name: str | None) -> bool:
    return reason_name in (None, "STOP", "FINISH_REASON_UNSPECIFIED")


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
        hedge_seconds: float = 2.0,
    ) -> None:
        self._client = client
        self.first_model = (
            first_model
            if first_model is not None
            else os.environ.get("FIRST_MODEL", "gemini-2.5-flash")
        )
        self.second_model = (
            second_model
            if second_model is not None
            else os.environ.get("SECOND_MODEL", "gemini-2.5-pro")
        )
        self.first_price_in = (
            first_price_in
            if first_price_in is not None
            else float(os.environ.get("FIRST_PRICE_IN") or 0.0)
        )
        self.first_price_out = (
            first_price_out
            if first_price_out is not None
            else float(os.environ.get("FIRST_PRICE_OUT") or 0.0)
        )
        self.second_price_in = (
            second_price_in
            if second_price_in is not None
            else float(os.environ.get("SECOND_PRICE_IN") or 0.0)
        )
        self.second_price_out = (
            second_price_out
            if second_price_out is not None
            else float(os.environ.get("SECOND_PRICE_OUT") or 0.0)
        )
        if cache_seconds is not None:
            self.cache_seconds = cache_seconds
        else:
            env_cache = os.environ.get("CACHE_SECONDS")
            self.cache_seconds = float(env_cache) if env_cache else 3600.0
        self.log_file = (
            log_file
            if log_file is not None
            else (os.environ.get("LOG_FILE") or "requests.jsonl")
        )
        self.hedge_seconds = hedge_seconds

        self.cache: dict[str, CacheEntry] = {}
        self.total_cost_usd: float = 0.0
        self._log_lock = asyncio.Lock()
        self.background_tasks: set[asyncio.Task[Any]] = set()

    def get_client(self) -> Any:
        if self._client is None:
            self._client = genai.Client()
        return self._client

    def _track_task(self, task: asyncio.Task[Any]) -> asyncio.Task[Any]:
        self.background_tasks.add(task)
        task.add_done_callback(self.background_tasks.discard)
        return task

    def _get_cached(self, question: str) -> str | None:
        if self.cache_seconds <= 0:
            return None
        entry = self.cache.get(question)
        if entry is None:
            return None
        if time.time() >= entry.expires_at:
            self.cache.pop(question, None)
            return None
        return entry.answer

    def _set_cached(self, question: str, answer: str) -> None:
        if self.cache_seconds <= 0:
            return
        self.cache[question] = CacheEntry(
            answer=answer,
            expires_at=time.time() + self.cache_seconds,
        )

    async def _write_log_line(self, record: dict[str, Any]) -> None:
        line = json.dumps(record) + "\n"
        log_path = Path(self.log_file)
        async with self._log_lock:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with log_path.open("a", encoding="utf-8") as f:
                f.write(line)
                f.flush()

    async def _run_non_stream(
        self, model: str, price_in: float, price_out: float, question: str
    ) -> ModelResult:
        try:
            client = self.get_client()
            response = await client.aio.models.generate_content(
                model=model,
                contents=question,
            )
        except Exception:
            return ModelResult(model=model, cost_usd=0.0, succeeded=False)

        usage = getattr(response, "usage_metadata", None)
        cost = _compute_cost(usage, price_in, price_out)

        if _is_prompt_blocked(response):
            return ModelResult(model=model, cost_usd=cost, succeeded=False)

        candidates = getattr(response, "candidates", None) or []
        if not candidates:
            return ModelResult(model=model, cost_usd=cost, succeeded=False)

        finish_reason = _finish_reason_name(
            getattr(candidates[0], "finish_reason", None)
        )
        text = _extract_text(response)
        if text is None:
            return ModelResult(model=model, cost_usd=cost, succeeded=False)

        cacheable = _is_cacheable_finish_reason(finish_reason)
        return ModelResult(
            model=model,
            text=text,
            cost_usd=cost,
            cacheable=cacheable,
            succeeded=True,
        )

    async def _finalize_non_stream_costs(
        self,
        question: str,
        winner: ModelResult | None,
        pending_tasks: set[asyncio.Task[ModelResult]],
        models_called: list[str],
        already_accounted_cost: float,
    ) -> None:
        extra_cost = 0.0
        if pending_tasks:
            results = await asyncio.gather(*pending_tasks, return_exceptions=True)
            for res in results:
                if isinstance(res, ModelResult):
                    extra_cost += res.cost_usd
        self.total_cost_usd += extra_cost
        total_req_cost = already_accounted_cost + extra_cost
        await self._write_log_line(
            {
                "question": question,
                "cost_usd": total_req_cost,
                "cached": False,
                "model": winner.model if winner else None,
                "models_called": models_called,
                "timestamp": time.time(),
            }
        )

    async def ask_non_stream(self, question: str) -> str:
        cached = self._get_cached(question)
        if cached is not None:
            await self._write_log_line(
                {
                    "question": question,
                    "cost_usd": 0.0,
                    "cached": True,
                    "model": None,
                    "models_called": [],
                    "timestamp": time.time(),
                }
            )
            return cached

        models_called = [self.first_model]
        task1 = asyncio.create_task(
            self._run_non_stream(
                self.first_model, self.first_price_in, self.first_price_out, question
            )
        )
        task2: asyncio.Task[ModelResult] | None = None

        winner: ModelResult | None = None
        accounted_cost = 0.0
        pending: set[asyncio.Task[ModelResult]] = set()

        done, still_pending = await asyncio.wait(
            {task1}, timeout=self.hedge_seconds
        )
        if task1 in done:
            res1 = task1.result()
            accounted_cost += res1.cost_usd
            if res1.succeeded:
                winner = res1
            else:
                models_called.append(self.second_model)
                task2 = asyncio.create_task(
                    self._run_non_stream(
                        self.second_model,
                        self.second_price_in,
                        self.second_price_out,
                        question,
                    )
                )
                res2 = await task2
                accounted_cost += res2.cost_usd
                if res2.succeeded:
                    winner = res2
        else:
            models_called.append(self.second_model)
            task2 = asyncio.create_task(
                self._run_non_stream(
                    self.second_model,
                    self.second_price_in,
                    self.second_price_out,
                    question,
                )
            )
            pending = set(still_pending) | {task2}
            while pending:
                done_now, pending = await asyncio.wait(
                    pending, return_when=asyncio.FIRST_COMPLETED
                )
                for t in done_now:
                    res = t.result()
                    accounted_cost += res.cost_usd
                    if res.succeeded and winner is None:
                        winner = res
                if winner is not None:
                    break

        self.total_cost_usd += accounted_cost

        if winner is not None and winner.cacheable and winner.text is not None:
            self._set_cached(question, winner.text)

        if pending:
            self._track_task(
                asyncio.create_task(
                    self._finalize_non_stream_costs(
                        question=question,
                        winner=winner,
                        pending_tasks=pending,
                        models_called=models_called,
                        already_accounted_cost=accounted_cost,
                    )
                )
            )
        else:
            await self._write_log_line(
                {
                    "question": question,
                    "cost_usd": accounted_cost,
                    "cached": False,
                    "model": winner.model if winner else None,
                    "models_called": models_called,
                    "timestamp": time.time(),
                }
            )

        if winner is None or winner.text is None:
            raise HTTPException(status_code=502, detail="Both models failed to answer")

        return winner.text

    async def _run_stream(
        self,
        state: StreamState,
        price_in: float,
        price_out: float,
        question: str,
    ) -> None:
        try:
            client = self.get_client()
            stream = await client.aio.models.generate_content_stream(
                model=state.model,
                contents=question,
            )
            async for chunk in stream:
                usage = getattr(chunk, "usage_metadata", None)
                if usage is not None:
                    state.cost_usd = _compute_cost(usage, price_in, price_out)

                if _is_prompt_blocked(chunk):
                    if not state.chunks:
                        state.failed = True
                        state.succeeded = False
                    state.cacheable = False
                    break

                candidates = getattr(chunk, "candidates", None) or []
                if candidates:
                    fr = _finish_reason_name(
                        getattr(candidates[0], "finish_reason", None)
                    )
                    if not _is_cacheable_finish_reason(fr):
                        state.cacheable = False

                text = _extract_text(chunk)
                if text:
                    state.chunks.append(text)
                    state.succeeded = True
                    await state.chunk_queue.put(text)
                    state.first_output_event.set()

            if not state.failed and not state.chunks:
                # Stream completed without error or block, but yielded no text
                state.failed = True
                state.succeeded = False
        except Exception:
            if not state.chunks:
                state.failed = True
                state.succeeded = False
            state.cacheable = False
        finally:
            await state.chunk_queue.put(None)
            state.first_output_event.set()

    async def _stream_orchestrator(
        self, question: str, client_queue: asyncio.Queue[str | None]
    ) -> None:
        models_called = [self.first_model]
        s1 = StreamState(model=self.first_model)
        t1 = asyncio.create_task(
            self._run_stream(
                s1, self.first_price_in, self.first_price_out, question
            )
        )
        s2: StreamState | None = None
        t2: asyncio.Task[None] | None = None

        winner: StreamState | None = None
        winner_task: asyncio.Task[None] | None = None
        loser_task: asyncio.Task[None] | None = None
        loser_state: StreamState | None = None

        try:
            try:
                await asyncio.wait_for(
                    s1.first_output_event.wait(), timeout=self.hedge_seconds
                )
            except asyncio.TimeoutError:
                pass

            if s1.first_output_event.is_set() and s1.succeeded:
                winner = s1
                winner_task = t1
            else:
                models_called.append(self.second_model)
                s2 = StreamState(model=self.second_model)
                t2 = asyncio.create_task(
                    self._run_stream(
                        s2, self.second_price_in, self.second_price_out, question
                    )
                )

                if s1.first_output_event.is_set():
                    # s1 already failed before hedge timeout
                    await s2.first_output_event.wait()
                    if s2.succeeded:
                        winner = s2
                        winner_task = t2
                    loser_task = t1
                    loser_state = s1
                else:
                    # Race s1 and s2 for first output
                    w1 = asyncio.create_task(s1.first_output_event.wait())
                    w2 = asyncio.create_task(s2.first_output_event.wait())
                    done_w, pending_w = await asyncio.wait(
                        {w1, w2}, return_when=asyncio.FIRST_COMPLETED
                    )
                    for p in pending_w:
                        p.cancel()

                    first_state = s1 if w1 in done_w else s2
                    second_state = s2 if w1 in done_w else s1
                    first_task = t1 if w1 in done_w else t2
                    second_task = t2 if w1 in done_w else t1

                    if first_state.succeeded:
                        winner = first_state
                        winner_task = first_task
                        loser_task = second_task
                        loser_state = second_state
                    else:
                        await second_state.first_output_event.wait()
                        if second_state.succeeded:
                            winner = second_state
                            winner_task = second_task
                            loser_task = first_task
                            loser_state = first_state

            if winner is not None and winner_task is not None:
                while True:
                    piece = await winner.chunk_queue.get()
                    await client_queue.put(piece)
                    if piece is None:
                        break
                await winner_task
                self.total_cost_usd += winner.cost_usd
                if winner.cacheable and winner.chunks:
                    self._set_cached(question, "".join(winner.chunks))
            else:
                await client_queue.put(None)
                await t1
                self.total_cost_usd += s1.cost_usd
                if t2 is not None and s2 is not None:
                    await t2
                    self.total_cost_usd += s2.cost_usd

            if loser_task is not None and loser_state is not None:
                await loser_task
                self.total_cost_usd += loser_state.cost_usd

            total_req_cost = s1.cost_usd + (s2.cost_usd if s2 is not None else 0.0)
            await self._write_log_line(
                {
                    "question": question,
                    "cost_usd": total_req_cost,
                    "cached": False,
                    "model": winner.model if winner else None,
                    "models_called": models_called,
                    "timestamp": time.time(),
                }
            )
        except Exception:
            await client_queue.put(None)

    async def ask_stream(self, question: str):
        cached = self._get_cached(question)
        if cached is not None:
            await self._write_log_line(
                {
                    "question": question,
                    "cost_usd": 0.0,
                    "cached": True,
                    "model": None,
                    "models_called": [],
                    "timestamp": time.time(),
                }
            )

            async def cached_gen():
                yield f"data: {json.dumps({'text': cached})}\n\n"
                yield "data: [DONE]\n\n"

            return cached_gen()

        client_queue: asyncio.Queue[str | None] = asyncio.Queue()
        self._track_task(
            asyncio.create_task(self._stream_orchestrator(question, client_queue))
        )

        async def live_gen():
            while True:
                piece = await client_queue.get()
                if piece is None:
                    yield "data: [DONE]\n\n"
                    break
                yield f"data: {json.dumps({'text': piece})}\n\n"

        return live_gen()


def create_app(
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
    hedge_seconds: float = 2.0,
) -> FastAPI:
    service = AnswerService(
        client=client,
        first_model=first_model,
        second_model=second_model,
        first_price_in=first_price_in,
        first_price_out=first_price_out,
        second_price_in=second_price_in,
        second_price_out=second_price_out,
        cache_seconds=cache_seconds,
        log_file=log_file,
        hedge_seconds=hedge_seconds,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        if service.background_tasks:
            await asyncio.gather(*list(service.background_tasks), return_exceptions=True)

    app = FastAPI(lifespan=lifespan)
    app.state.service = service

    @app.post("/ask")
    async def ask(req: AskRequest):
        if req.stream:
            gen = await service.ask_stream(req.question)
            return StreamingResponse(gen, media_type="text/event-stream")
        answer = await service.ask_non_stream(req.question)
        return {"answer": answer}

    @app.get("/stats")
    async def stats():
        return {"total_cost_usd": service.total_cost_usd}

    return app


app = create_app()
