from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time
from typing import Any, AsyncIterator

from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.responses import JSONResponse, StreamingResponse
from google import genai
from google.genai import types
from pydantic import BaseModel


class AskRequest(BaseModel):
    question: str
    stream: bool = False


@dataclass
class CacheEntry:
    answer: str
    model: str
    expires_at: float


@dataclass
class ModelSpec:
    name: str
    price_in: float
    price_out: float


@dataclass
class Config:
    first_model: ModelSpec
    second_model: ModelSpec
    cache_seconds: float
    log_file: Path
    hedge_seconds: float = 2.0

    @classmethod
    def from_env(cls) -> Config:
        cache_raw = os.environ.get("CACHE_SECONDS", "").strip()
        cache_seconds = float(cache_raw) if cache_raw else 3600.0
        return cls(
            first_model=ModelSpec(
                name=os.environ.get("FIRST_MODEL", "gemini-2.5-flash"),
                price_in=float(os.environ.get("FIRST_PRICE_IN", "0") or 0),
                price_out=float(os.environ.get("FIRST_PRICE_OUT", "0") or 0),
            ),
            second_model=ModelSpec(
                name=os.environ.get("SECOND_MODEL", "gemini-2.5-pro"),
                price_in=float(os.environ.get("SECOND_PRICE_IN", "0") or 0),
                price_out=float(os.environ.get("SECOND_PRICE_OUT", "0") or 0),
            ),
            cache_seconds=cache_seconds,
            log_file=Path(os.environ.get("LOG_FILE", "requests.log")),
            hedge_seconds=float(os.environ.get("HEDGE_SECONDS", "2.0") or 2.0),
        )


def _enum_name(val: Any) -> str | None:
    if val is None:
        return None
    if hasattr(val, "name"):
        return str(val.name)
    s = str(val)
    if "." in s:
        return s.split(".")[-1]
    return s


def _is_blocked_response(response: Any) -> bool:
    prompt_feedback = getattr(response, "prompt_feedback", None)
    if prompt_feedback is not None:
        block_reason = _enum_name(getattr(prompt_feedback, "block_reason", None))
        if block_reason and block_reason != "BLOCKED_REASON_UNSPECIFIED":
            return True

    candidates = getattr(response, "candidates", None)
    if candidates:
        finish_reason = _enum_name(getattr(candidates[0], "finish_reason", None))
        if finish_reason in {
            "SAFETY",
            "RECITATION",
            "BLOCKLIST",
            "PROHIBITED_CONTENT",
            "SPII",
            "MALFORMED_FUNCTION_CALL",
            "IMAGE_SAFETY",
            "IMAGE_PROHIBITED_CONTENT",
            "IMAGE_RECITATION",
            "MODEL_ARMOR",
        }:
            return True
    return False


def _is_cacheable_finish_reason(finish_reason: Any) -> bool:
    name = _enum_name(finish_reason)
    return name in (None, "STOP", "FINISH_REASON_UNSPECIFIED")


def _extract_finish_reason(response: Any) -> Any:
    candidates = getattr(response, "candidates", None)
    if candidates:
        return getattr(candidates[0], "finish_reason", None)
    return None


def _extract_text(response: Any) -> str | None:
    try:
        return getattr(response, "text", None)
    except ValueError:
        return None


def _compute_cost(usage_metadata: Any, spec: ModelSpec) -> float:
    if usage_metadata is None:
        return 0.0
    in_tokens = getattr(usage_metadata, "prompt_token_count", 0) or 0
    out_tokens = (getattr(usage_metadata, "candidates_token_count", 0) or 0) + (
        getattr(usage_metadata, "thoughts_token_count", 0) or 0
    )
    return (in_tokens * spec.price_in + out_tokens * spec.price_out) / 1_000_000.0


@dataclass
class NonStreamResult:
    model: str
    answer: str | None = None
    cacheable: bool = False
    cost_usd: float = 0.0
    error: str | None = None


class StreamRunner:
    """Runs a single model's streaming call to completion independently of client disconnect."""

    def __init__(self, client: Any, spec: ModelSpec, question: str) -> None:
        self.client = client
        self.spec = spec
        self.question = question
        self.queue: asyncio.Queue[str | None] = asyncio.Queue()
        self.first_chunk_event = asyncio.Event()
        self.done_event = asyncio.Event()
        self.chunks: list[str] = []
        self.cost_usd: float = 0.0
        self.cacheable: bool = False
        self.error: str | None = None
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._run())

    async def _run(self) -> None:
        last_usage: Any = None
        last_finish_reason: Any = None
        blocked = False
        try:
            stream = await self.client.aio.models.generate_content_stream(
                model=self.spec.name,
                contents=self.question,
            )
            async for chunk in stream:
                usage = getattr(chunk, "usage_metadata", None)
                if usage is not None:
                    last_usage = usage
                fr = _extract_finish_reason(chunk)
                if fr is not None:
                    last_finish_reason = fr
                if _is_blocked_response(chunk):
                    blocked = True
                    break
                text = _extract_text(chunk)
                if text:
                    self.chunks.append(text)
                    await self.queue.put(text)
                    self.first_chunk_event.set()

            if blocked:
                self.error = "blocked"
            elif not self.chunks:
                self.error = "empty_response"
            else:
                self.cacheable = _is_cacheable_finish_reason(last_finish_reason)
        except Exception as exc:
            self.error = str(exc)
        finally:
            self.cost_usd = _compute_cost(last_usage, self.spec)
            await self.queue.put(None)
            self.first_chunk_event.set()
            self.done_event.set()


class ServiceState:
    def __init__(self, config: Config, client: Any = None) -> None:
        self.config = config
        self._client = client
        self.cache: dict[str, CacheEntry] = {}
        self.total_cost_usd: float = 0.0
        self._stats_lock = asyncio.Lock()
        self._log_lock = asyncio.Lock()

    def get_client(self) -> Any:
        if self._client is None:
            self._client = genai.Client()
        return self._client

    def get_cached(self, question: str) -> CacheEntry | None:
        entry = self.cache.get(question)
        if entry is None:
            return None
        if time.monotonic() >= entry.expires_at:
            return None
        return entry

    def set_cached(self, question: str, answer: str, model: str) -> None:
        if self.config.cache_seconds <= 0:
            return
        self.cache[question] = CacheEntry(
            answer=answer,
            model=model,
            expires_at=time.monotonic() + self.config.cache_seconds,
        )

    async def record_request(
        self,
        *,
        question: str,
        stream: bool,
        cached: bool,
        winning_model: str | None,
        models_called: list[str],
        cost_usd: float,
        status: str,
    ) -> None:
        async with self._stats_lock:
            self.total_cost_usd += cost_usd

        log_entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "question": question,
            "stream": stream,
            "cached": cached,
            "model": winning_model,
            "models_called": models_called,
            "status": status,
            "cost_usd": cost_usd,
        }
        line = json.dumps(log_entry) + "\n"
        async with self._log_lock:
            self.config.log_file.parent.mkdir(parents=True, exist_ok=True)
            with self.config.log_file.open("a", encoding="utf-8") as f:
                f.write(line)


class RequestFinalizer:
    """Ensures cost accounting and logging run exactly once even on client disconnect."""

    def __init__(self, coro_factory: Any) -> None:
        self._coro_factory = coro_factory
        self._task: asyncio.Task[None] | None = None

    def ensure_started(self) -> asyncio.Task[None]:
        if self._task is None:
            self._task = asyncio.create_task(self._coro_factory())
        return self._task

    async def wait(self) -> None:
        await asyncio.shield(self.ensure_started())


async def _call_non_streaming(client: Any, spec: ModelSpec, question: str) -> NonStreamResult:
    try:
        response = await client.aio.models.generate_content(
            model=spec.name,
            contents=question,
        )
        cost = _compute_cost(getattr(response, "usage_metadata", None), spec)
        if _is_blocked_response(response):
            return NonStreamResult(model=spec.name, cost_usd=cost, error="blocked")
        text = _extract_text(response)
        if not text:
            return NonStreamResult(model=spec.name, cost_usd=cost, error="empty_response")
        finish_reason = _extract_finish_reason(response)
        cacheable = _is_cacheable_finish_reason(finish_reason)
        return NonStreamResult(
            model=spec.name,
            answer=text,
            cacheable=cacheable,
            cost_usd=cost,
        )
    except Exception as exc:
        return NonStreamResult(model=spec.name, error=str(exc))


def create_app(config: Config | None = None, client: Any = None) -> FastAPI:
    cfg = config or Config.from_env()
    state = ServiceState(cfg, client=client)
    app = FastAPI(title="Answer Service")
    app.state.service = state

    @app.get("/stats")
    async def get_stats() -> dict[str, float]:
        return {"total_cost_usd": state.total_cost_usd}

    @app.post("/ask")
    async def ask(req: AskRequest, background_tasks: BackgroundTasks) -> Any:
        cached_entry = state.get_cached(req.question)
        if cached_entry is not None:
            await state.record_request(
                question=req.question,
                stream=req.stream,
                cached=True,
                winning_model=cached_entry.model,
                models_called=[],
                cost_usd=0.0,
                status="ok",
            )
            if req.stream:
                async def cached_sse() -> AsyncIterator[str]:
                    yield f"data: {json.dumps({'text': cached_entry.answer})}\n\n"
                    yield "data: [DONE]\n\n"

                return StreamingResponse(cached_sse(), media_type="text/event-stream")
            return {"answer": cached_entry.answer}

        gemini_client = state.get_client()

        if not req.stream:
            return await _handle_non_streaming(state, gemini_client, req, background_tasks)
        return await _handle_streaming(state, gemini_client, req, background_tasks)

    return app


async def _handle_non_streaming(
    state: ServiceState,
    gemini_client: Any,
    req: AskRequest,
    background_tasks: BackgroundTasks,
) -> Any:
    cfg = state.config
    task1 = asyncio.create_task(_call_non_streaming(gemini_client, cfg.first_model, req.question))
    task2: asyncio.Task[NonStreamResult] | None = None
    winner: NonStreamResult | None = None
    status = "ok"

    async def finalize() -> None:
        results: list[NonStreamResult] = []
        models_called: list[str] = []
        try:
            r1 = await task1
            results.append(r1)
            models_called.append(r1.model)
        except Exception:
            models_called.append(cfg.first_model.name)

        if task2 is not None:
            try:
                r2 = await task2
                results.append(r2)
                models_called.append(r2.model)
            except Exception:
                models_called.append(cfg.second_model.name)

        total_cost = sum(r.cost_usd for r in results)
        await state.record_request(
            question=req.question,
            stream=False,
            cached=False,
            winning_model=winner.model if winner else None,
            models_called=models_called,
            cost_usd=total_cost,
            status=status,
        )

    finalizer = RequestFinalizer(finalize)

    try:
        done, _ = await asyncio.wait({task1}, timeout=cfg.hedge_seconds)
        if task1 in done:
            r1 = task1.result()
            if r1.error is None and r1.answer is not None:
                winner = r1
            else:
                task2 = asyncio.create_task(
                    _call_non_streaming(gemini_client, cfg.second_model, req.question)
                )
                r2 = await task2
                if r2.error is None and r2.answer is not None:
                    winner = r2
        else:
            task2 = asyncio.create_task(
                _call_non_streaming(gemini_client, cfg.second_model, req.question)
            )
            done2, pending2 = await asyncio.wait(
                {task1, task2}, return_when=asyncio.FIRST_COMPLETED
            )
            for t in done2:
                res = t.result()
                if res.error is None and res.answer is not None:
                    winner = res
                    break
            if winner is None and pending2:
                other = next(iter(pending2))
                res = await other
                if res.error is None and res.answer is not None:
                    winner = res

        if winner is None or winner.answer is None:
            status = "error"
            await finalizer.wait()
            raise HTTPException(status_code=502, detail="Both models failed to answer")

        if winner.cacheable:
            state.set_cached(req.question, winner.answer, winner.model)

        background_tasks.add_task(finalizer.wait)
        return JSONResponse({"answer": winner.answer}, background=background_tasks)
    except HTTPException:
        raise
    except BaseException:
        status = "disconnected"
        finalizer.ensure_started()
        raise


async def _handle_streaming(
    state: ServiceState,
    gemini_client: Any,
    req: AskRequest,
    background_tasks: BackgroundTasks,
) -> StreamingResponse:
    cfg = state.config
    runner1 = StreamRunner(gemini_client, cfg.first_model, req.question)
    runner1.start()
    runner2: StreamRunner | None = None
    winner: StreamRunner | None = None
    status = "ok"

    async def finalize() -> None:
        await runner1.done_event.wait()
        models_called = [runner1.spec.name]
        total_cost = runner1.cost_usd
        if runner2 is not None:
            await runner2.done_event.wait()
            models_called.append(runner2.spec.name)
            total_cost += runner2.cost_usd

        if winner is not None and winner.error is None and winner.cacheable and winner.chunks:
            state.set_cached(req.question, "".join(winner.chunks), winner.spec.name)

        await state.record_request(
            question=req.question,
            stream=True,
            cached=False,
            winning_model=winner.spec.name if winner else None,
            models_called=models_called,
            cost_usd=total_cost,
            status=status,
        )

    finalizer = RequestFinalizer(finalize)

    try:
        try:
            await asyncio.wait_for(runner1.first_chunk_event.wait(), timeout=cfg.hedge_seconds)
        except asyncio.TimeoutError:
            pass

        if runner1.first_chunk_event.is_set() and runner1.error is None:
            winner = runner1
        else:
            runner2 = StreamRunner(gemini_client, cfg.second_model, req.question)
            runner2.start()

            wait_tasks: dict[asyncio.Task[bool], StreamRunner] = {
                asyncio.create_task(runner2.first_chunk_event.wait()): runner2
            }
            if not runner1.first_chunk_event.is_set():
                wait_tasks[asyncio.create_task(runner1.first_chunk_event.wait())] = runner1

            pending = set(wait_tasks.keys())
            while pending and winner is None:
                done_w, pending = await asyncio.wait(
                    pending, return_when=asyncio.FIRST_COMPLETED
                )
                for wt in done_w:
                    r = wait_tasks[wt]
                    if r.error is None:
                        winner = r
                        break
            for pt in pending:
                pt.cancel()

        if winner is None:
            status = "error"
            await finalizer.wait()
            raise HTTPException(status_code=502, detail="Both models failed to answer")

        async def sse_generator() -> AsyncIterator[str]:
            nonlocal status
            try:
                while True:
                    chunk = await winner.queue.get()
                    if chunk is None:
                        break
                    yield f"data: {json.dumps({'text': chunk})}\n\n"
                if winner.error is None:
                    yield "data: [DONE]\n\n"
                else:
                    status = "error"
            except BaseException:
                status = "disconnected"
                finalizer.ensure_started()
                raise
            finally:
                finalizer.ensure_started()

        background_tasks.add_task(finalizer.wait)
        return StreamingResponse(
            sse_generator(),
            media_type="text/event-stream",
            background=background_tasks,
        )
    except HTTPException:
        raise
    except BaseException:
        status = "disconnected"
        finalizer.ensure_started()
        raise


app = create_app()
