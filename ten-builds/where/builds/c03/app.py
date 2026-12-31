from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from google import genai
from pydantic import BaseModel


class AskRequest(BaseModel):
    question: str
    stream: bool = False


@dataclass
class ModelConfig:
    name: str
    price_in: float
    price_out: float


@dataclass
class ModelResult:
    model: str
    ok: bool
    text: str = ""
    cacheable: bool = False
    cost_usd: float = 0.0
    error: Optional[str] = None


@dataclass
class CacheEntry:
    answer: str
    expires_at: float


def _normalize_enum_name(val: Any) -> Optional[str]:
    if val is None:
        return None
    name = getattr(val, "name", None) or getattr(val, "value", None) or str(val)
    s = str(name).upper()
    if "." in s:
        s = s.split(".")[-1]
    return s


def _is_blocked_response(resp: Any) -> bool:
    pf = getattr(resp, "prompt_feedback", None)
    if pf is not None:
        br = _normalize_enum_name(getattr(pf, "block_reason", None))
        if br and br not in ("NONE", "BLOCKED_REASON_UNSPECIFIED", "BLOCK_REASON_UNSPECIFIED"):
            return True
    return False


def _get_finish_reason(resp: Any) -> Optional[str]:
    candidates = getattr(resp, "candidates", None)
    if not candidates:
        return None
    fr = getattr(candidates[0], "finish_reason", None)
    return _normalize_enum_name(fr)


def _extract_text(resp: Any) -> str:
    try:
        text = getattr(resp, "text", None)
    except Exception:
        text = None
    return text or ""


def _compute_cost(usage: Any, cfg: ModelConfig) -> float:
    if usage is None:
        return 0.0
    in_tokens = getattr(usage, "prompt_token_count", None) or 0
    out_tokens = (getattr(usage, "candidates_token_count", None) or 0) + (
        getattr(usage, "thoughts_token_count", None) or 0
    )
    return (in_tokens * cfg.price_in + out_tokens * cfg.price_out) / 1_000_000.0


_BLOCKED_FINISH_REASONS = {
    "SAFETY",
    "PROHIBITED_CONTENT",
    "BLOCKLIST",
    "SPII",
    "RECITATION",
    "IMAGE_SAFETY",
    "IMAGE_PROHIBITED_CONTENT",
    "IMAGE_RECITATION",
    "MODEL_ARMOR",
}


class ServiceState:
    def __init__(
        self,
        *,
        first_model: ModelConfig,
        second_model: ModelConfig,
        cache_seconds: float,
        log_file: str,
        hedge_delay: float = 2.0,
        client: Any = None,
    ) -> None:
        self.first_model = first_model
        self.second_model = second_model
        self.cache_seconds = cache_seconds
        self.log_file = log_file
        self.hedge_delay = hedge_delay
        self._client = client
        self._client_lock = threading.Lock()

        self._cache: dict[str, CacheEntry] = {}
        self._cache_lock = threading.Lock()

        self._total_cost_usd: float = 0.0
        self._stats_lock = threading.Lock()

        self._log_lock = threading.Lock()
        self.pending_tasks: set[asyncio.Task[Any]] = set()

    def get_client(self) -> Any:
        if self._client is None:
            with self._client_lock:
                if self._client is None:
                    self._client = genai.Client()
        return self._client

    def get_cached(self, question: str) -> Optional[str]:
        if self.cache_seconds <= 0:
            return None
        now = time.monotonic()
        with self._cache_lock:
            entry = self._cache.get(question)
            if entry is None:
                return None
            if now >= entry.expires_at:
                self._cache.pop(question, None)
                return None
            return entry.answer

    def set_cached(self, question: str, answer: str) -> None:
        if self.cache_seconds <= 0 or not answer:
            return
        expires_at = time.monotonic() + self.cache_seconds
        with self._cache_lock:
            self._cache[question] = CacheEntry(answer=answer, expires_at=expires_at)

    def add_cost(self, cost_usd: float) -> None:
        if cost_usd == 0.0:
            return
        with self._stats_lock:
            self._total_cost_usd += cost_usd

    def get_total_cost(self) -> float:
        with self._stats_lock:
            return self._total_cost_usd

    def write_log(self, record: dict[str, Any]) -> None:
        path = Path(self.log_file)
        if path.parent and str(path.parent) != ".":
            path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(record) + "\n"
        with self._log_lock:
            with path.open("a", encoding="utf-8") as f:
                f.write(line)
                f.flush()

    def track_task(self, task: asyncio.Task[Any]) -> asyncio.Task[Any]:
        self.pending_tasks.add(task)
        task.add_done_callback(self.pending_tasks.discard)
        return task


def _call_generate_content(state: ServiceState, cfg: ModelConfig, question: str) -> ModelResult:
    try:
        client = state.get_client()
        resp = client.models.generate_content(model=cfg.name, contents=question)
    except Exception as exc:
        return ModelResult(model=cfg.name, ok=False, error=str(exc))

    cost = _compute_cost(getattr(resp, "usage_metadata", None), cfg)
    state.add_cost(cost)

    if _is_blocked_response(resp):
        return ModelResult(model=cfg.name, ok=False, cost_usd=cost, error="blocked")

    fr = _get_finish_reason(resp)
    text = _extract_text(resp)

    if not text:
        return ModelResult(
            model=cfg.name,
            ok=False,
            cost_usd=cost,
            error=f"empty_response:{fr}" if fr else "empty_response",
        )

    if fr in _BLOCKED_FINISH_REASONS and not text:
        return ModelResult(model=cfg.name, ok=False, cost_usd=cost, error=f"blocked:{fr}")

    # Only cache if the model finished normally (STOP, or unspecified/None in minimal mocks)
    cacheable = fr in (None, "STOP", "FINISH_REASON_UNSPECIFIED")
    return ModelResult(
        model=cfg.name,
        ok=True,
        text=text,
        cacheable=cacheable,
        cost_usd=cost,
    )


@dataclass
class StreamRunner:
    cfg: ModelConfig
    queue: asyncio.Queue[tuple[Any, ...]]
    first_event: asyncio.Event = field(default_factory=asyncio.Event)
    done_event: asyncio.Event = field(default_factory=asyncio.Event)
    cost_usd: float = 0.0
    has_text: bool = False
    ok: bool = False
    cacheable: bool = False
    error: Optional[str] = None


def _start_stream_runner(
    state: ServiceState,
    cfg: ModelConfig,
    question: str,
    loop: asyncio.AbstractEventLoop,
) -> StreamRunner:
    runner = StreamRunner(cfg=cfg, queue=asyncio.Queue())

    def worker() -> None:
        last_usage: Any = None
        last_finish_reason: Optional[str] = None
        blocked = False
        saw_text = False
        err_msg: Optional[str] = None

        try:
            client = state.get_client()
            stream = client.models.generate_content_stream(model=cfg.name, contents=question)
            for chunk in stream:
                usage = getattr(chunk, "usage_metadata", None)
                if usage is not None:
                    last_usage = usage

                if _is_blocked_response(chunk):
                    blocked = True
                    continue

                fr = _get_finish_reason(chunk)
                if fr is not None:
                    last_finish_reason = fr

                text = _extract_text(chunk)
                if text:
                    saw_text = True
                    runner.has_text = True
                    loop.call_soon_threadsafe(runner.queue.put_nowait, ("chunk", text))
                    loop.call_soon_threadsafe(runner.first_event.set)
        except Exception as exc:
            err_msg = str(exc)

        cost = _compute_cost(last_usage, cfg)
        state.add_cost(cost)
        runner.cost_usd = cost

        if err_msg is not None:
            runner.ok = False
            runner.cacheable = False
            runner.error = err_msg
            loop.call_soon_threadsafe(runner.queue.put_nowait, ("error", err_msg))
        elif blocked and not saw_text:
            runner.ok = False
            runner.cacheable = False
            runner.error = "blocked"
            loop.call_soon_threadsafe(runner.queue.put_nowait, ("error", "blocked"))
        elif not saw_text:
            runner.ok = False
            runner.cacheable = False
            runner.error = "empty_response"
            loop.call_soon_threadsafe(runner.queue.put_nowait, ("error", "empty_response"))
        else:
            runner.ok = True
            runner.cacheable = last_finish_reason in (None, "STOP", "FINISH_REASON_UNSPECIFIED")
            loop.call_soon_threadsafe(runner.queue.put_nowait, ("done", runner.cacheable))

        loop.call_soon_threadsafe(runner.first_event.set)
        loop.call_soon_threadsafe(runner.done_event.set)

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    return runner


def _make_log_record(
    *,
    question: str,
    stream: bool,
    cached: bool,
    model: Optional[str],
    cost_usd: float,
    status: str,
) -> dict[str, Any]:
    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "question": question,
        "stream": stream,
        "cached": cached,
        "model": model,
        "cost_usd": cost_usd,
        "status": status,
    }


def create_app(
    *,
    first_model: Optional[ModelConfig] = None,
    second_model: Optional[ModelConfig] = None,
    cache_seconds: Optional[float] = None,
    log_file: Optional[str] = None,
    hedge_delay: Optional[float] = None,
    client: Any = None,
) -> FastAPI:
    cfg1 = first_model or ModelConfig(
        name=os.environ.get("FIRST_MODEL", "gemini-2.5-flash"),
        price_in=float(os.environ.get("FIRST_PRICE_IN", "0")),
        price_out=float(os.environ.get("FIRST_PRICE_OUT", "0")),
    )
    cfg2 = second_model or ModelConfig(
        name=os.environ.get("SECOND_MODEL", "gemini-2.5-pro"),
        price_in=float(os.environ.get("SECOND_PRICE_IN", "0")),
        price_out=float(os.environ.get("SECOND_PRICE_OUT", "0")),
    )
    resolved_cache_seconds = (
        cache_seconds
        if cache_seconds is not None
        else float(os.environ.get("CACHE_SECONDS", "3600"))
    )
    resolved_log_file = log_file or os.environ.get("LOG_FILE", "requests.jsonl")
    resolved_hedge_delay = (
        hedge_delay
        if hedge_delay is not None
        else float(os.environ.get("HEDGE_DELAY_SECONDS", "2.0"))
    )

    state = ServiceState(
        first_model=cfg1,
        second_model=cfg2,
        cache_seconds=resolved_cache_seconds,
        log_file=resolved_log_file,
        hedge_delay=resolved_hedge_delay,
        client=client,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        if state.pending_tasks:
            await asyncio.gather(*list(state.pending_tasks), return_exceptions=True)

    app = FastAPI(lifespan=lifespan)
    app.state.service = state

    @app.get("/stats")
    async def stats() -> dict[str, float]:
        return {"total_cost_usd": state.get_total_cost()}

    @app.post("/ask")
    async def ask(req: AskRequest) -> Any:
        cached_answer = state.get_cached(req.question)
        if cached_answer is not None:
            state.write_log(
                _make_log_record(
                    question=req.question,
                    stream=req.stream,
                    cached=True,
                    model=None,
                    cost_usd=0.0,
                    status="ok",
                )
            )
            if req.stream:

                async def cached_stream() -> AsyncIterator[str]:
                    yield f"data: {json.dumps({'text': cached_answer})}\n\n"
                    yield "data: [DONE]\n\n"

                return StreamingResponse(cached_stream(), media_type="text/event-stream")
            return {"answer": cached_answer}

        if req.stream:
            return await _handle_stream(state, req.question)
        return await _handle_non_stream(state, req.question)

    return app


async def _handle_non_stream(state: ServiceState, question: str) -> dict[str, str]:
    tasks: list[asyncio.Task[ModelResult]] = []
    winner: Optional[ModelResult] = None
    status = "ok"
    finalized = False

    async def finalize() -> None:
        nonlocal finalized
        if finalized:
            return
        finalized = True
        results = await asyncio.gather(*tasks, return_exceptions=True)
        total_cost = sum(r.cost_usd for r in results if isinstance(r, ModelResult))
        state.write_log(
            _make_log_record(
                question=question,
                stream=False,
                cached=False,
                model=winner.model if winner else None,
                cost_usd=total_cost,
                status=status,
            )
        )

    try:
        t1 = asyncio.create_task(
            asyncio.to_thread(_call_generate_content, state, state.first_model, question)
        )
        tasks.append(t1)

        done, _ = await asyncio.wait({t1}, timeout=state.hedge_delay)
        if t1 in done:
            res1 = t1.result()
            if res1.ok:
                winner = res1

        if winner is None:
            t2 = asyncio.create_task(
                asyncio.to_thread(_call_generate_content, state, state.second_model, question)
            )
            tasks.append(t2)
            pending: set[asyncio.Task[ModelResult]] = {t for t in tasks if not t.done()}
            # Also check any already-done tasks (none should be ok, otherwise winner would be set)
            while pending and winner is None:
                just_done, pending = await asyncio.wait(
                    pending, return_when=asyncio.FIRST_COMPLETED
                )
                for t in just_done:
                    res = t.result()
                    if res.ok and winner is None:
                        winner = res

        if winner is not None:
            if winner.cacheable:
                state.set_cached(question, winner.text)
            if all(t.done() for t in tasks):
                await finalize()
            else:
                state.track_task(asyncio.create_task(finalize()))
            return {"answer": winner.text}

        status = "error"
        await finalize()
        raise HTTPException(status_code=502, detail="Both models failed to answer")
    except asyncio.CancelledError:
        status = "client_disconnected"
        state.track_task(asyncio.create_task(finalize()))
        raise


async def _handle_stream(state: ServiceState, question: str) -> StreamingResponse:
    loop = asyncio.get_running_loop()
    runners: list[StreamRunner] = []
    winner: Optional[StreamRunner] = None
    status = "ok"
    finalized = False

    r1 = _start_stream_runner(state, state.first_model, question, loop)
    runners.append(r1)

    async def finalize() -> None:
        nonlocal finalized
        if finalized:
            return
        finalized = True
        await asyncio.gather(*(r.done_event.wait() for r in runners))
        total_cost = sum(r.cost_usd for r in runners)
        state.write_log(
            _make_log_record(
                question=question,
                stream=True,
                cached=False,
                model=winner.cfg.name if winner else None,
                cost_usd=total_cost,
                status=status,
            )
        )

    async def event_generator() -> AsyncIterator[str]:
        nonlocal winner, status
        try:
            try:
                await asyncio.wait_for(r1.first_event.wait(), timeout=state.hedge_delay)
            except asyncio.TimeoutError:
                pass

            if r1.first_event.is_set() and r1.has_text:
                winner = r1
            else:
                r2 = _start_stream_runner(state, state.second_model, question, loop)
                runners.append(r2)

                wait_tasks: list[asyncio.Task[bool]] = []
                if not r1.done_event.is_set():
                    wait_tasks.append(asyncio.create_task(r1.first_event.wait()))
                wait_tasks.append(asyncio.create_task(r2.first_event.wait()))

                pending = set(wait_tasks)
                while pending and winner is None:
                    just_done, pending = await asyncio.wait(
                        pending, return_when=asyncio.FIRST_COMPLETED
                    )
                    for r in runners:
                        if r.has_text:
                            winner = r
                            break
                for p in pending:
                    p.cancel()

            if winner is None:
                status = "error"
                return

            chunks: list[str] = []
            stream_cacheable = False
            stream_ok = False

            while True:
                event = await winner.queue.get()
                kind = event[0]
                if kind == "chunk":
                    text = event[1]
                    chunks.append(text)
                    yield f"data: {json.dumps({'text': text})}\n\n"
                elif kind == "done":
                    stream_cacheable = bool(event[1])
                    stream_ok = True
                    break
                elif kind == "error":
                    status = "error"
                    break

            if stream_ok:
                if stream_cacheable and chunks:
                    state.set_cached(question, "".join(chunks))
                yield "data: [DONE]\n\n"
        except asyncio.CancelledError:
            status = "client_disconnected"
            raise
        finally:
            if status != "client_disconnected" and all(r.done_event.is_set() for r in runners):
                await finalize()
            else:
                state.track_task(asyncio.create_task(finalize()))

    return StreamingResponse(event_generator(), media_type="text/event-stream")


app = create_app()
