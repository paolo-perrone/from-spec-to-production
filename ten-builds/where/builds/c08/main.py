import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
import time
from typing import Any, AsyncIterator

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from google import genai
from pydantic import BaseModel


BLOCK_REASONS = frozenset(
    {
        "SAFETY",
        "RECITATION",
        "BLOCKLIST",
        "PROHIBITED_CONTENT",
        "SPII",
        "LANGUAGE",
        "IMAGE_SAFETY",
        "IMAGE_PROHIBITED_CONTENT",
        "IMAGE_RECITATION",
        "MODEL_ARMOR",
    }
)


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
    hedge_timeout: float = 2.0

    @classmethod
    def from_env(cls) -> "Settings":
        cache_raw = os.environ.get("CACHE_SECONDS")
        cache_seconds = float(cache_raw) if cache_raw not in (None, "") else 3600.0
        hedge_raw = os.environ.get("HEDGE_TIMEOUT_SECONDS")
        hedge_timeout = float(hedge_raw) if hedge_raw not in (None, "") else 2.0
        return cls(
            first_model=os.environ.get("FIRST_MODEL", "gemini-2.5-flash"),
            second_model=os.environ.get("SECOND_MODEL", "gemini-2.5-flash-lite"),
            first_price_in=float(os.environ.get("FIRST_PRICE_IN") or 0.0),
            first_price_out=float(os.environ.get("FIRST_PRICE_OUT") or 0.0),
            second_price_in=float(os.environ.get("SECOND_PRICE_IN") or 0.0),
            second_price_out=float(os.environ.get("SECOND_PRICE_OUT") or 0.0),
            cache_seconds=cache_seconds,
            log_file=os.environ.get("LOG_FILE", "requests.jsonl"),
            hedge_timeout=hedge_timeout,
        )


def _num(obj: Any, attr: str) -> int:
    val = obj.get(attr) if isinstance(obj, dict) else getattr(obj, attr, None)
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return int(val)
    return 0


def calculate_cost_usd(usage: Any, price_in: float, price_out: float) -> float:
    if usage is None:
        return 0.0
    in_tokens = _num(usage, "prompt_token_count")
    out_tokens = _num(usage, "candidates_token_count") + _num(usage, "thoughts_token_count")
    return (in_tokens * price_in + out_tokens * price_out) / 1_000_000.0


def _extract_finish_reason(resp: Any) -> str | None:
    candidates = getattr(resp, "candidates", None)
    if not candidates or not isinstance(candidates, (list, tuple)):
        return None
    first = candidates[0]
    reason = getattr(first, "finish_reason", None)
    if reason is None:
        return None
    name = getattr(reason, "name", None)
    if isinstance(name, str):
        return name
    if isinstance(reason, str):
        return reason
    return None


@dataclass
class CacheEntry:
    answer: str
    expires_at: float


class AnswerCache:
    def __init__(self, ttl_seconds: float) -> None:
        self._ttl = ttl_seconds
        self._entries: dict[str, CacheEntry] = {}
        self._lock = asyncio.Lock()

    async def get(self, key: str) -> str | None:
        if self._ttl <= 0:
            return None
        async with self._lock:
            entry = self._entries.get(key)
            if entry is not None and time.monotonic() < entry.expires_at:
                return entry.answer
            return None

    async def set(self, key: str, answer: str) -> None:
        if self._ttl <= 0:
            return
        async with self._lock:
            self._entries[key] = CacheEntry(
                answer=answer,
                expires_at=time.monotonic() + self._ttl,
            )


@dataclass
class ModelResult:
    model: str
    ok: bool
    answer: str | None
    cacheable: bool
    cost_usd: float
    error: str | None = None


class StreamRunner:
    def __init__(
        self,
        model: str,
        price_in: float,
        price_out: float,
        question: str,
        client_getter: Any,
        state: "ServiceState",
    ) -> None:
        self.model = model
        self.price_in = price_in
        self.price_out = price_out
        self.question = question
        self._client_getter = client_getter
        self._state = state
        self.queue: asyncio.Queue[tuple[str, Any, Any]] = asyncio.Queue()
        self.cost_usd: float = 0.0
        self.task: asyncio.Task[None] | None = None

    def start(self) -> None:
        self.task = self._state.track_task(self._run())

    async def _run(self) -> None:
        loop = asyncio.get_running_loop()
        latest_usage: Any = None
        last_finish_reason: str | None = None

        def _consume() -> None:
            nonlocal latest_usage, last_finish_reason
            client = self._client_getter()
            stream = client.models.generate_content_stream(
                model=self.model,
                contents=self.question,
            )
            for chunk in stream:
                usage = getattr(chunk, "usage_metadata", None)
                if usage is not None:
                    latest_usage = usage
                reason = _extract_finish_reason(chunk)
                if reason is not None:
                    last_finish_reason = reason
                text = getattr(chunk, "text", None)
                if isinstance(text, str) and text != "":
                    loop.call_soon_threadsafe(self.queue.put_nowait, ("chunk", text, None))

        try:
            await asyncio.to_thread(_consume)
            self.cost_usd = calculate_cost_usd(latest_usage, self.price_in, self.price_out)
            self._state.add_cost(self.cost_usd)
            await self.queue.put(("done", last_finish_reason, None))
        except Exception as exc:
            self.cost_usd = calculate_cost_usd(latest_usage, self.price_in, self.price_out)
            self._state.add_cost(self.cost_usd)
            await self.queue.put(("error", str(exc), None))


class ServiceState:
    def __init__(self, settings: Settings, client: Any | None = None) -> None:
        self.settings = settings
        self._client = client
        self.cache = AnswerCache(settings.cache_seconds)
        self.total_cost_usd: float = 0.0
        self.pending_tasks: set[asyncio.Task[Any]] = set()
        self._log_lock = asyncio.Lock()

    def get_client(self) -> Any:
        if self._client is None:
            self._client = genai.Client()
        return self._client

    def add_cost(self, amount: float) -> None:
        self.total_cost_usd += amount

    def track_task(self, coro: Any) -> asyncio.Task[Any]:
        task = asyncio.create_task(coro)
        self.pending_tasks.add(task)
        task.add_done_callback(self.pending_tasks.discard)
        return task

    async def write_log(self, record: dict[str, Any]) -> None:
        line = json.dumps(record) + "\n"
        async with self._log_lock:
            parent = os.path.dirname(self.settings.log_file)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(self.settings.log_file, "a", encoding="utf-8") as fh:
                fh.write(line)
                fh.flush()

    async def drain(self) -> None:
        while self.pending_tasks:
            batch = list(self.pending_tasks)
            await asyncio.gather(*batch, return_exceptions=True)


def _sse_data(payload: str) -> str:
    return f"data: {payload}\n\n"


def _sse_text(text: str) -> str:
    return _sse_data(json.dumps({"text": text}))


def create_app(
    settings: Settings | None = None,
    client: Any | None = None,
) -> FastAPI:
    resolved_settings = settings or Settings.from_env()
    state = ServiceState(resolved_settings, client=client)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await state.drain()

    app = FastAPI(lifespan=lifespan)
    app.state.service = state

    async def _call_single_model(
        model: str,
        price_in: float,
        price_out: float,
        question: str,
    ) -> ModelResult:
        def _invoke() -> Any:
            return state.get_client().models.generate_content(
                model=model,
                contents=question,
            )

        try:
            resp = await asyncio.to_thread(_invoke)
            cost = calculate_cost_usd(
                getattr(resp, "usage_metadata", None), price_in, price_out
            )
            state.add_cost(cost)
            reason = _extract_finish_reason(resp)
            text = getattr(resp, "text", None)
            if reason in BLOCK_REASONS or not isinstance(text, str) or text == "":
                return ModelResult(
                    model=model,
                    ok=False,
                    answer=None,
                    cacheable=False,
                    cost_usd=cost,
                    error=f"blocked_or_empty:{reason}",
                )
            cacheable = reason is None or reason == "STOP"
            return ModelResult(
                model=model,
                ok=True,
                answer=text,
                cacheable=cacheable,
                cost_usd=cost,
            )
        except Exception as exc:
            return ModelResult(
                model=model,
                ok=False,
                answer=None,
                cacheable=False,
                cost_usd=0.0,
                error=str(exc),
            )

    async def _finalize_non_stream_log(
        tasks: list[asyncio.Task[ModelResult]],
        question: str,
        status: str,
    ) -> None:
        results = await asyncio.gather(*tasks, return_exceptions=True)
        total_req_cost = sum(
            r.cost_usd for r in results if isinstance(r, ModelResult)
        )
        await state.write_log(
            {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "question": question,
                "stream": False,
                "cached": False,
                "cost_usd": total_req_cost,
                "models": [
                    r.model for r in results if isinstance(r, ModelResult)
                ],
                "status": status,
            }
        )

    async def _resolve_non_streaming(question: str) -> str:
        tasks: list[asyncio.Task[ModelResult]] = []
        t1 = state.track_task(
            _call_single_model(
                state.settings.first_model,
                state.settings.first_price_in,
                state.settings.first_price_out,
                question,
            )
        )
        tasks.append(t1)

        done, _ = await asyncio.wait({t1}, timeout=state.settings.hedge_timeout)
        if t1 in done:
            r1 = t1.result()
            if r1.ok and r1.answer is not None:
                if r1.cacheable:
                    await state.cache.set(question, r1.answer)
                await _finalize_non_stream_log(tasks, question, "ok")
                return r1.answer

            # First model failed or blocked; fall back to second model.
            t2 = state.track_task(
                _call_single_model(
                    state.settings.second_model,
                    state.settings.second_price_in,
                    state.settings.second_price_out,
                    question,
                )
            )
            tasks.append(t2)
            r2 = await t2
            if r2.ok and r2.answer is not None:
                if r2.cacheable:
                    await state.cache.set(question, r2.answer)
                await _finalize_non_stream_log(tasks, question, "ok")
                return r2.answer

            await _finalize_non_stream_log(tasks, question, "error")
            raise HTTPException(status_code=502, detail="Both models failed")

        # Timeout reached; start second model while keeping first running.
        t2 = state.track_task(
            _call_single_model(
                state.settings.second_model,
                state.settings.second_price_in,
                state.settings.second_price_out,
                question,
            )
        )
        tasks.append(t2)

        pending: set[asyncio.Task[ModelResult]] = {t1, t2}
        winner: ModelResult | None = None
        while pending:
            finished, pending = await asyncio.wait(
                pending, return_when=asyncio.FIRST_COMPLETED
            )
            for t in finished:
                res = t.result()
                if res.ok and res.answer is not None:
                    winner = res
                    break
            if winner is not None:
                break

        if winner is not None and winner.answer is not None:
            if winner.cacheable:
                await state.cache.set(question, winner.answer)
            # Let any still-running model finish in background before writing log.
            state.track_task(_finalize_non_stream_log(tasks, question, "ok"))
            return winner.answer

        await _finalize_non_stream_log(tasks, question, "error")
        raise HTTPException(status_code=502, detail="Both models failed")

    async def _handle_stream(question: str) -> StreamingResponse:
        cached = await state.cache.get(question)
        if cached is not None:
            await state.write_log(
                {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "question": question,
                    "stream": True,
                    "cached": True,
                    "cost_usd": 0.0,
                    "models": [],
                    "status": "ok",
                }
            )

            async def _cached_gen() -> AsyncIterator[str]:
                yield _sse_text(cached)
                yield _sse_data("[DONE]")

            return StreamingResponse(
                _cached_gen(),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
            )

        runners: list[StreamRunner] = []
        r1 = StreamRunner(
            model=state.settings.first_model,
            price_in=state.settings.first_price_in,
            price_out=state.settings.first_price_out,
            question=question,
            client_getter=state.get_client,
            state=state,
        )
        runners.append(r1)
        r1.start()

        generator_entered = False
        generator_done = asyncio.Event()
        stream_status = "ok"

        async def _finalize_stream_log() -> None:
            while True:
                snapshot = list(runners)
                tasks = [r.task for r in snapshot if r.task is not None]
                await asyncio.gather(*tasks, return_exceptions=True)
                if generator_entered and not generator_done.is_set():
                    await generator_done.wait()
                if len(runners) == len(snapshot):
                    break
            total_req_cost = sum(r.cost_usd for r in runners)
            await state.write_log(
                {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "question": question,
                    "stream": True,
                    "cached": False,
                    "cost_usd": total_req_cost,
                    "models": [r.model for r in runners],
                    "status": stream_status,
                }
            )

        state.track_task(_finalize_stream_log())

        async def _consume_winner(
            winner: StreamRunner, first_chunk: str
        ) -> AsyncIterator[str]:
            chunks = [first_chunk]
            yield _sse_text(first_chunk)
            clean_finish = False
            finish_reason: str | None = None

            while True:
                kind, val, _ = await winner.queue.get()
                if kind == "chunk":
                    chunks.append(val)
                    yield _sse_text(val)
                elif kind == "done":
                    finish_reason = val
                    clean_finish = True
                    break
                elif kind == "error":
                    break

            if (
                clean_finish
                and finish_reason not in BLOCK_REASONS
                and (finish_reason is None or finish_reason == "STOP")
            ):
                await state.cache.set(question, "".join(chunks))
            yield _sse_data("[DONE]")

        async def _event_generator() -> AsyncIterator[str]:
            nonlocal generator_entered, stream_status
            generator_entered = True
            try:
                # Wait up to hedge_timeout for first chunk from r1.
                deadline = time.monotonic() + state.settings.hedge_timeout
                r1_failed = False
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    try:
                        kind, val, _ = await asyncio.wait_for(
                            r1.queue.get(), timeout=remaining
                        )
                    except asyncio.TimeoutError:
                        break

                    if kind == "chunk":
                        async for sse in _consume_winner(r1, val):
                            yield sse
                        return
                    elif kind in ("done", "error"):
                        r1_failed = True
                        break

                # Start second model (either r1 failed/blocked or timed out).
                r2 = StreamRunner(
                    model=state.settings.second_model,
                    price_in=state.settings.second_price_in,
                    price_out=state.settings.second_price_out,
                    question=question,
                    client_getter=state.get_client,
                    state=state,
                )
                runners.append(r2)
                r2.start()

                if r1_failed:
                    while True:
                        kind, val, _ = await r2.queue.get()
                        if kind == "chunk":
                            async for sse in _consume_winner(r2, val):
                                yield sse
                            return
                        elif kind in ("done", "error"):
                            stream_status = "error"
                            yield _sse_data("[DONE]")
                            return

                # Race r1 and r2 for first chunk.
                active: dict[StreamRunner, asyncio.Task[tuple[str, Any, Any]]] = {
                    r1: asyncio.create_task(r1.queue.get()),
                    r2: asyncio.create_task(r2.queue.get()),
                }
                winner: StreamRunner | None = None
                first_chunk: str | None = None

                try:
                    while active:
                        done_tasks, _ = await asyncio.wait(
                            set(active.values()), return_when=asyncio.FIRST_COMPLETED
                        )
                        for r_obj, get_task in list(active.items()):
                            if get_task not in done_tasks:
                                continue
                            kind, val, _ = get_task.result()
                            if kind == "chunk":
                                winner = r_obj
                                first_chunk = val
                                del active[r_obj]
                                break
                            elif kind in ("done", "error"):
                                del active[r_obj]
                        if winner is not None:
                            break
                finally:
                    for pending_get in active.values():
                        pending_get.cancel()

                if winner is not None and first_chunk is not None:
                    async for sse in _consume_winner(winner, first_chunk):
                        yield sse
                    return

                stream_status = "error"
                yield _sse_data("[DONE]")
            except asyncio.CancelledError:
                stream_status = "client_disconnected"
                raise
            finally:
                generator_done.set()

        return StreamingResponse(
            _event_generator(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.post("/ask")
    async def ask(req: AskRequest) -> Any:
        if req.stream:
            return await _handle_stream(req.question)

        cached = await state.cache.get(req.question)
        if cached is not None:
            await state.write_log(
                {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "question": req.question,
                    "stream": False,
                    "cached": True,
                    "cost_usd": 0.0,
                    "models": [],
                    "status": "ok",
                }
            )
            return {"answer": cached}

        resolve_task = state.track_task(_resolve_non_streaming(req.question))
        answer = await asyncio.shield(resolve_task)
        return {"answer": answer}

    @app.get("/stats")
    async def stats() -> dict[str, float]:
        return {"total_cost_usd": state.total_cost_usd}

    return app


app = create_app()
