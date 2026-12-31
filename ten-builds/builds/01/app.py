from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Callable

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from google import genai
from pydantic import BaseModel

HEDGE_TIMEOUT_SECONDS = 2.0


def _env_float(name: str, default: float = 0.0) -> float:
    val = os.environ.get(name, "").strip()
    return float(val) if val else default


def _env_int(name: str, default: int) -> int:
    val = os.environ.get(name, "").strip()
    return int(val) if val else default


@dataclass
class ModelSpec:
    name: str
    price_in: float
    price_out: float


@dataclass
class Settings:
    first_model: ModelSpec
    second_model: ModelSpec
    cache_seconds: int
    log_file: str
    hedge_timeout: float = HEDGE_TIMEOUT_SECONDS

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            first_model=ModelSpec(
                name=os.environ.get("FIRST_MODEL", "").strip(),
                price_in=_env_float("FIRST_PRICE_IN", 0.0),
                price_out=_env_float("FIRST_PRICE_OUT", 0.0),
            ),
            second_model=ModelSpec(
                name=os.environ.get("SECOND_MODEL", "").strip(),
                price_in=_env_float("SECOND_PRICE_IN", 0.0),
                price_out=_env_float("SECOND_PRICE_OUT", 0.0),
            ),
            cache_seconds=_env_int("CACHE_SECONDS", 3600),
            log_file=os.environ.get("LOG_FILE", "").strip(),
        )


@dataclass
class CacheEntry:
    answer: str
    expires_at: float


@dataclass
class ServiceState:
    settings: Settings
    client_factory: Callable[[], Any] = genai.Client
    _client: Any = None
    _cache: dict[str, CacheEntry] = field(default_factory=dict)
    _total_cost_usd: float = 0.0
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def get_client(self) -> Any:
        if self._client is None:
            with self._lock:
                if self._client is None:
                    self._client = self.client_factory()
        return self._client

    def get_cached(self, question: str) -> str | None:
        if self.settings.cache_seconds <= 0:
            return None
        now = time.monotonic()
        with self._lock:
            entry = self._cache.get(question)
            if entry is None:
                return None
            if now >= entry.expires_at:
                del self._cache[question]
                return None
            return entry.answer

    def set_cached(self, question: str, answer: str) -> None:
        if self.settings.cache_seconds <= 0:
            return
        expires_at = time.monotonic() + self.settings.cache_seconds
        with self._lock:
            self._cache[question] = CacheEntry(answer=answer, expires_at=expires_at)

    def record_cost(
        self,
        *,
        model: str,
        cached: bool,
        stream: bool,
        input_tokens: int,
        output_tokens: int,
        cost_usd: float,
    ) -> None:
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "model": model,
            "cached": cached,
            "stream": stream,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cost_usd": cost_usd,
        }
        line = json.dumps(entry) + "\n"
        with self._lock:
            self._total_cost_usd += cost_usd
            if self.settings.log_file:
                log_dir = os.path.dirname(self.settings.log_file)
                if log_dir:
                    os.makedirs(log_dir, exist_ok=True)
                with open(self.settings.log_file, "a", encoding="utf-8") as f:
                    f.write(line)

    @property
    def total_cost_usd(self) -> float:
        with self._lock:
            return round(self._total_cost_usd, 12)


def _extract_tokens(usage_metadata: Any) -> tuple[int, int]:
    if usage_metadata is None:
        return 0, 0
    input_tokens = getattr(usage_metadata, "prompt_token_count", 0) or 0
    candidates_tokens = getattr(usage_metadata, "candidates_token_count", 0) or 0
    thoughts_tokens = getattr(usage_metadata, "thoughts_token_count", 0) or 0
    return int(input_tokens), int(candidates_tokens + thoughts_tokens)


def _compute_cost(spec: ModelSpec, input_tokens: int, output_tokens: int) -> float:
    return (input_tokens * spec.price_in + output_tokens * spec.price_out) / 1_000_000.0


def _consume_task_exception(task: asyncio.Task[Any]) -> None:
    if not task.cancelled():
        task.exception()


async def _generate_hedged(
    state: ServiceState, question: str
) -> tuple[ModelSpec, Any]:
    client = state.get_client()
    first = state.settings.first_model
    second = state.settings.second_model

    if not first.name:
        raise HTTPException(status_code=500, detail="FIRST_MODEL is not configured")

    def call_model(model_name: str) -> Any:
        return client.models.generate_content(model=model_name, contents=question)

    t1 = asyncio.create_task(asyncio.to_thread(call_model, first.name))
    done, _ = await asyncio.wait({t1}, timeout=state.settings.hedge_timeout)

    if t1 in done:
        try:
            return first, t1.result()
        except Exception as exc:
            if not second.name:
                raise HTTPException(status_code=502, detail=f"Model failed: {exc}") from exc
            t2 = asyncio.create_task(asyncio.to_thread(call_model, second.name))
            try:
                return second, await t2
            except Exception as exc2:
                raise HTTPException(
                    status_code=502, detail=f"Both models failed: {exc2}"
                ) from exc2

    # Nothing came back within hedge_timeout: start second model, keep first running
    if not second.name:
        try:
            return first, await t1
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Model failed: {exc}") from exc

    t2 = asyncio.create_task(asyncio.to_thread(call_model, second.name))
    task_to_spec = {t1: first, t2: second}
    pending: set[asyncio.Task[Any]] = {t1, t2}
    errors: list[Exception] = []

    while pending:
        finished, pending = await asyncio.wait(
            pending, return_when=asyncio.FIRST_COMPLETED
        )
        for task in finished:
            try:
                result = task.result()
                for leftover in pending:
                    leftover.add_done_callback(_consume_task_exception)
                return task_to_spec[task], result
            except Exception as exc:
                errors.append(exc)

    raise HTTPException(
        status_code=502,
        detail=f"Both models failed: {'; '.join(str(e) for e in errors)}",
    )


_STREAM_END = object()


class _StreamHandle:
    def __init__(self, spec: ModelSpec, queue: asyncio.Queue[tuple[str, Any]]) -> None:
        self.spec = spec
        self.queue = queue
        self.finished = False


def _start_stream_worker(
    client: Any,
    spec: ModelSpec,
    question: str,
    loop: asyncio.AbstractEventLoop,
) -> _StreamHandle:
    queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
    handle = _StreamHandle(spec=spec, queue=queue)

    def worker() -> None:
        try:
            stream = client.models.generate_content_stream(
                model=spec.name, contents=question
            )
            for chunk in stream:
                loop.call_soon_threadsafe(queue.put_nowait, ("chunk", chunk))
            loop.call_soon_threadsafe(queue.put_nowait, ("end", _STREAM_END))
        except Exception as exc:
            loop.call_soon_threadsafe(queue.put_nowait, ("error", exc))

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    return handle


async def _stream_hedged(
    state: ServiceState, question: str
) -> AsyncIterator[str]:
    client = state.get_client()
    first = state.settings.first_model
    second = state.settings.second_model

    if not first.name:
        raise HTTPException(status_code=500, detail="FIRST_MODEL is not configured")

    loop = asyncio.get_running_loop()
    h1 = _start_stream_worker(client, first, question, loop)

    winner: _StreamHandle | None = None
    first_item: tuple[str, Any] | None = None

    # Wait up to hedge_timeout for the first model's initial chunk
    get1 = asyncio.create_task(h1.queue.get())
    done, _ = await asyncio.wait({get1}, timeout=state.settings.hedge_timeout)

    if get1 in done:
        kind, payload = get1.result()
        if kind != "error":
            winner = h1
            first_item = (kind, payload)
        else:
            h1.finished = True
            if not second.name:
                raise HTTPException(
                    status_code=502, detail=f"Model failed: {payload}"
                )
            h2 = _start_stream_worker(client, second, question, loop)
            kind2, payload2 = await h2.queue.get()
            if kind2 == "error":
                raise HTTPException(
                    status_code=502, detail=f"Both models failed: {payload2}"
                )
            winner = h2
            first_item = (kind2, payload2)
    else:
        # Timed out waiting for first model
        if not second.name:
            kind, payload = await get1
            if kind == "error":
                raise HTTPException(
                    status_code=502, detail=f"Model failed: {payload}"
                )
            winner = h1
            first_item = (kind, payload)
        else:
            h2 = _start_stream_worker(client, second, question, loop)
            get2 = asyncio.create_task(h2.queue.get())
            pending_gets: dict[asyncio.Task[tuple[str, Any]], _StreamHandle] = {
                get1: h1,
                get2: h2,
            }
            while pending_gets and winner is None:
                finished, _ = await asyncio.wait(
                    set(pending_gets.keys()),
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for t in finished:
                    handle = pending_gets.pop(t)
                    kind, payload = t.result()
                    if kind == "error":
                        handle.finished = True
                        continue
                    winner = handle
                    first_item = (kind, payload)
                    for leftover in pending_gets:
                        leftover.cancel()
                    break

            if winner is None:
                raise HTTPException(status_code=502, detail="Both models failed")

    assert winner is not None and first_item is not None

    chunks_text: list[str] = []
    last_usage: Any = None

    async def process_item(kind: str, payload: Any) -> str | None:
        nonlocal last_usage
        if kind == "end":
            return None
        if kind == "error":
            raise payload
        if getattr(payload, "usage_metadata", None) is not None:
            last_usage = payload.usage_metadata
        text = getattr(payload, "text", None) or ""
        if text:
            chunks_text.append(text)
            return f"data: {json.dumps({'text': text})}\n\n"
        return ""

    # Yield first item
    sse = await process_item(*first_item)
    if sse is None:
        full_answer = "".join(chunks_text)
        in_tok, out_tok = _extract_tokens(last_usage)
        cost = _compute_cost(winner.spec, in_tok, out_tok)
        state.set_cached(question, full_answer)
        state.record_cost(
            model=winner.spec.name,
            cached=False,
            stream=True,
            input_tokens=in_tok,
            output_tokens=out_tok,
            cost_usd=cost,
        )
        yield "data: [DONE]\n\n"
        return
    if sse:
        yield sse

    # Yield remaining items from winner
    while True:
        kind, payload = await winner.queue.get()
        sse = await process_item(kind, payload)
        if sse is None:
            break
        if sse:
            yield sse

    full_answer = "".join(chunks_text)
    in_tok, out_tok = _extract_tokens(last_usage)
    cost = _compute_cost(winner.spec, in_tok, out_tok)
    state.set_cached(question, full_answer)
    state.record_cost(
        model=winner.spec.name,
        cached=False,
        stream=True,
        input_tokens=in_tok,
        output_tokens=out_tok,
        cost_usd=cost,
    )
    yield "data: [DONE]\n\n"


class AskRequest(BaseModel):
    question: str
    stream: bool = False


def create_app(
    settings: Settings | None = None,
    client_factory: Callable[[], Any] = genai.Client,
) -> FastAPI:
    app = FastAPI()
    app.state.service = ServiceState(
        settings=settings or Settings.from_env(),
        client_factory=client_factory,
    )

    @app.post("/ask")
    async def ask(req: AskRequest) -> Any:
        state: ServiceState = app.state.service
        cached_answer = state.get_cached(req.question)

        if cached_answer is not None:
            state.record_cost(
                model="cache",
                cached=True,
                stream=req.stream,
                input_tokens=0,
                output_tokens=0,
                cost_usd=0.0,
            )
            if req.stream:

                async def cached_stream() -> AsyncIterator[str]:
                    if cached_answer:
                        yield f"data: {json.dumps({'text': cached_answer})}\n\n"
                    yield "data: [DONE]\n\n"

                return StreamingResponse(
                    cached_stream(),
                    media_type="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
                )
            return {"answer": cached_answer}

        if req.stream:
            generator = _stream_hedged(state, req.question)
            # Prime up to first SSE event or completion before returning headers
            # so initial failures surface as HTTP 502 rather than broken stream.
            first_sse: str | None = None
            try:
                first_sse = await generator.__anext__()
            except StopAsyncIteration:
                first_sse = None

            async def primed_stream() -> AsyncIterator[str]:
                if first_sse is not None:
                    yield first_sse
                async for item in generator:
                    yield item

            return StreamingResponse(
                primed_stream(),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
            )

        spec, response = await _generate_hedged(state, req.question)
        answer = getattr(response, "text", None) or ""
        in_tok, out_tok = _extract_tokens(getattr(response, "usage_metadata", None))
        cost = _compute_cost(spec, in_tok, out_tok)

        state.set_cached(req.question, answer)
        state.record_cost(
            model=spec.name,
            cached=False,
            stream=False,
            input_tokens=in_tok,
            output_tokens=out_tok,
            cost_usd=cost,
        )
        return {"answer": answer}

    @app.get("/stats")
    async def stats() -> dict[str, float]:
        state: ServiceState = app.state.service
        return {"total_cost_usd": state.total_cost_usd}

    return app


app = create_app()
