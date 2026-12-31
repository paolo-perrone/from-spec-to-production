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
from pydantic import BaseModel


class AskRequest(BaseModel):
    question: str
    stream: bool = False


@dataclass
class CacheEntry:
    answer: str
    expires_at: float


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


def load_settings() -> Settings:
    cache_raw = os.environ.get("CACHE_SECONDS")
    cache_seconds = float(cache_raw) if cache_raw not in (None, "") else 3600.0
    return Settings(
        first_model=os.environ.get("FIRST_MODEL", "gemini-2.5-flash"),
        second_model=os.environ.get("SECOND_MODEL", "gemini-2.5-pro"),
        first_price_in=float(os.environ.get("FIRST_PRICE_IN") or 0.0),
        first_price_out=float(os.environ.get("FIRST_PRICE_OUT") or 0.0),
        second_price_in=float(os.environ.get("SECOND_PRICE_IN") or 0.0),
        second_price_out=float(os.environ.get("SECOND_PRICE_OUT") or 0.0),
        cache_seconds=cache_seconds,
        log_file=os.environ.get("LOG_FILE", "requests.jsonl"),
    )


def compute_cost(prompt_tokens: int, output_tokens: int, price_in: float, price_out: float) -> float:
    return (prompt_tokens * price_in + output_tokens * price_out) / 1_000_000.0


def extract_usage(response: Any) -> tuple[int, int]:
    usage = getattr(response, "usage_metadata", None)
    if usage is None:
        return 0, 0
    prompt = getattr(usage, "prompt_token_count", None) or 0
    cand = getattr(usage, "candidates_token_count", None) or 0
    thoughts = getattr(usage, "thoughts_token_count", None) or 0
    return int(prompt), int(cand) + int(thoughts)


def extract_finish_reason(response: Any) -> str | None:
    candidates = getattr(response, "candidates", None)
    if not candidates:
        return None
    fr = getattr(candidates[0], "finish_reason", None)
    if fr is None:
        return None
    return fr.value if hasattr(fr, "value") else str(fr)


def extract_text(response: Any) -> str:
    try:
        text = getattr(response, "text", None)
        return text or ""
    except ValueError:
        return ""


def is_blocked_response(response: Any) -> bool:
    pf = getattr(response, "prompt_feedback", None)
    if pf is not None and getattr(pf, "block_reason", None) is not None:
        return True
    candidates = getattr(response, "candidates", None)
    if candidates is not None and len(candidates) == 0:
        return True
    fr = extract_finish_reason(response)
    if fr in (
        "SAFETY",
        "RECITATION",
        "BLOCKLIST",
        "PROHIBITED_CONTENT",
        "SPII",
        "IMAGE_SAFETY",
        "IMAGE_PROHIBITED_CONTENT",
        "MODEL_ARMOR",
    ):
        if not extract_text(response):
            return True
    return False


def is_cacheable(finish_reason: str | None, completed_cleanly: bool, answer: str) -> bool:
    if not completed_cleanly or not answer:
        return False
    return finish_reason in (None, "STOP")


@dataclass
class ModelRun:
    model: str
    price_in: float
    price_out: float
    cost_usd: float = 0.0
    cost_recorded: bool = False
    ok: bool = False
    text: str = ""
    finish_reason: str | None = None
    completed_cleanly: bool = False
    error: str | None = None
    chunk_queue: asyncio.Queue[str | None] = field(default_factory=asyncio.Queue)
    first_chunk_event: asyncio.Event = field(default_factory=asyncio.Event)
    done_event: asyncio.Event = field(default_factory=asyncio.Event)


def get_genai_client(app: FastAPI) -> Any:
    if app.state.genai_client is None:
        app.state.genai_client = genai.Client()
    return app.state.genai_client


def record_run_cost(app: FastAPI, run: ModelRun) -> None:
    if not run.cost_recorded:
        app.state.total_cost_usd += run.cost_usd
        run.cost_recorded = True


def write_log_line(log_file: str, payload: dict[str, Any]) -> None:
    parent = os.path.dirname(log_file)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(log_file, "a", encoding="utf-8") as f:
        f.write(json.dumps(payload) + "\n")
        f.flush()


def spawn_background_task(app: FastAPI, coro: Any) -> asyncio.Task[Any]:
    task = asyncio.create_task(coro)
    app.state.background_tasks.add(task)
    task.add_done_callback(app.state.background_tasks.discard)
    return task


async def execute_non_stream(app: FastAPI, run: ModelRun, question: str) -> ModelRun:
    try:
        client = get_genai_client(app)
        resp = await client.aio.models.generate_content(
            model=run.model,
            contents=question,
        )
        prompt_tokens, output_tokens = extract_usage(resp)
        run.cost_usd = compute_cost(prompt_tokens, output_tokens, run.price_in, run.price_out)
        run.finish_reason = extract_finish_reason(resp)
        text = extract_text(resp)
        if is_blocked_response(resp) or (not text and run.finish_reason != "STOP"):
            run.ok = False
            run.error = "blocked_or_empty"
        else:
            run.ok = True
            run.text = text
            run.completed_cleanly = True
    except Exception as exc:
        run.ok = False
        run.error = str(exc)
    finally:
        record_run_cost(app, run)
        run.done_event.set()
    return run


async def execute_stream(app: FastAPI, run: ModelRun, question: str) -> ModelRun:
    prompt_tokens = 0
    output_tokens = 0
    parts: list[str] = []
    try:
        client = get_genai_client(app)
        stream = await client.aio.models.generate_content_stream(
            model=run.model,
            contents=question,
        )
        async for chunk in stream:
            usage = getattr(chunk, "usage_metadata", None)
            if usage is not None:
                pt = getattr(usage, "prompt_token_count", None)
                ct = getattr(usage, "candidates_token_count", None)
                tt = getattr(usage, "thoughts_token_count", None)
                if pt is not None:
                    prompt_tokens = int(pt)
                if ct is not None or tt is not None:
                    output_tokens = int(ct or 0) + int(tt or 0)

            fr = extract_finish_reason(chunk)
            if fr is not None:
                run.finish_reason = fr

            if is_blocked_response(chunk) and not parts:
                run.ok = False
                run.error = "blocked"
                break

            piece = extract_text(chunk)
            if piece:
                parts.append(piece)
                await run.chunk_queue.put(piece)
                if not run.first_chunk_event.is_set():
                    run.ok = True
                    run.first_chunk_event.set()
        else:
            run.completed_cleanly = True
            run.text = "".join(parts)
            if not parts:
                run.ok = False
                run.error = run.error or "empty"
    except Exception as exc:
        run.ok = False
        run.error = str(exc)
    finally:
        run.cost_usd = compute_cost(prompt_tokens, output_tokens, run.price_in, run.price_out)
        record_run_cost(app, run)
        await run.chunk_queue.put(None)
        if not run.first_chunk_event.is_set():
            run.first_chunk_event.set()
        run.done_event.set()
    return run


def get_cached_answer(app: FastAPI, question: str) -> str | None:
    entry: CacheEntry | None = app.state.cache.get(question)
    if entry is None:
        return None
    if time.monotonic() < entry.expires_at:
        return entry.answer
    return None


def set_cached_answer(app: FastAPI, question: str, answer: str, cache_seconds: float) -> None:
    if cache_seconds <= 0:
        return
    app.state.cache[question] = CacheEntry(
        answer=answer,
        expires_at=time.monotonic() + cache_seconds,
    )


def create_app(
    *,
    genai_client: Any = None,
    hedge_delay: float = 2.0,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        if app.state.background_tasks:
            await asyncio.gather(*list(app.state.background_tasks), return_exceptions=True)

    app = FastAPI(lifespan=lifespan)
    app.state.genai_client = genai_client
    app.state.hedge_delay = hedge_delay
    app.state.total_cost_usd = 0.0
    app.state.cache: dict[str, CacheEntry] = {}
    app.state.background_tasks: set[asyncio.Task[Any]] = set()

    @app.get("/stats")
    async def stats() -> dict[str, float]:
        return {"total_cost_usd": round(app.state.total_cost_usd, 12)}

    @app.post("/ask")
    async def ask(req: AskRequest, request: Request) -> Any:
        settings = load_settings()
        cached = get_cached_answer(app, req.question)
        if cached is not None:
            write_log_line(
                settings.log_file,
                {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "question": req.question,
                    "model": None,
                    "cached": True,
                    "stream": req.stream,
                    "cost_usd": 0.0,
                    "status": "ok",
                },
            )
            if req.stream:
                async def cached_stream() -> AsyncIterator[str]:
                    yield f"data: {json.dumps({'text': cached})}\n\n"
                    yield "data: [DONE]\n\n"

                return StreamingResponse(cached_stream(), media_type="text/event-stream")
            return {"answer": cached}

        if req.stream:
            return await _handle_stream(app, req, settings)
        return await _handle_non_stream(app, req, settings)

    return app


async def _finalize_runs(
    app: FastAPI,
    settings: Settings,
    question: str,
    stream: bool,
    runs: list[ModelRun],
    tasks: list[asyncio.Task[Any]],
    winner: ModelRun | None,
    status: str,
) -> None:
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
    for run in runs:
        record_run_cost(app, run)
    if winner is not None and is_cacheable(winner.finish_reason, winner.completed_cleanly, winner.text):
        set_cached_answer(app, question, winner.text, settings.cache_seconds)
    total_req_cost = sum(r.cost_usd for r in runs)
    write_log_line(
        settings.log_file,
        {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "question": question,
            "model": winner.model if winner else None,
            "cached": False,
            "stream": stream,
            "cost_usd": round(total_req_cost, 12),
            "status": status,
        },
    )


async def _handle_non_stream(app: FastAPI, req: AskRequest, settings: Settings) -> dict[str, str]:
    run1 = ModelRun(
        model=settings.first_model,
        price_in=settings.first_price_in,
        price_out=settings.first_price_out,
    )
    run2 = ModelRun(
        model=settings.second_model,
        price_in=settings.second_price_in,
        price_out=settings.second_price_out,
    )
    runs: list[ModelRun] = [run1]
    tasks: list[asyncio.Task[Any]] = []
    t1 = spawn_background_task(app, execute_non_stream(app, run1, req.question))
    tasks.append(t1)
    winner: ModelRun | None = None
    finalized = False

    try:
        done, _ = await asyncio.wait({t1}, timeout=app.state.hedge_delay)
        if t1 in done:
            if run1.ok:
                winner = run1
            else:
                runs.append(run2)
                t2 = spawn_background_task(app, execute_non_stream(app, run2, req.question))
                tasks.append(t2)
                await t2
                if run2.ok:
                    winner = run2
        else:
            runs.append(run2)
            t2 = spawn_background_task(app, execute_non_stream(app, run2, req.question))
            tasks.append(t2)
            done_first, pending = await asyncio.wait({t1, t2}, return_when=asyncio.FIRST_COMPLETED)
            first_task = next(iter(done_first))
            first_run = run1 if first_task is t1 else run2
            other_task = next(iter(pending))
            other_run = run2 if first_task is t1 else run1

            if first_run.ok:
                winner = first_run
            else:
                await other_task
                if other_run.ok:
                    winner = other_run

        if winner is None:
            finalized = True
            await _finalize_runs(app, settings, req.question, False, runs, tasks, None, "error")
            raise HTTPException(status_code=502, detail="Both models failed")

        if is_cacheable(winner.finish_reason, winner.completed_cleanly, winner.text):
            set_cached_answer(app, req.question, winner.text, settings.cache_seconds)

        finalized = True
        fin_task = spawn_background_task(
            app,
            _finalize_runs(app, settings, req.question, False, runs, tasks, winner, "ok"),
        )
        if all(t.done() for t in tasks):
            await fin_task
        return {"answer": winner.text}
    except asyncio.CancelledError:
        if not finalized:
            spawn_background_task(
                app,
                _finalize_runs(app, settings, req.question, False, runs, tasks, winner, "client_disconnected"),
            )
        raise


async def _handle_stream(app: FastAPI, req: AskRequest, settings: Settings) -> StreamingResponse:
    run1 = ModelRun(
        model=settings.first_model,
        price_in=settings.first_price_in,
        price_out=settings.first_price_out,
    )
    run2 = ModelRun(
        model=settings.second_model,
        price_in=settings.second_price_in,
        price_out=settings.second_price_out,
    )
    runs: list[ModelRun] = [run1]
    t1 = spawn_background_task(app, execute_stream(app, run1, req.question))
    tasks: list[asyncio.Task[Any]] = [t1]

    async def event_stream() -> AsyncIterator[str]:
        winner: ModelRun | None = None
        finalized = False
        status = "ok"
        try:
            w1 = asyncio.create_task(run1.first_chunk_event.wait())
            done, _ = await asyncio.wait({w1}, timeout=app.state.hedge_delay)
            if w1 in done:
                if run1.ok:
                    winner = run1
                else:
                    runs.append(run2)
                    t2 = spawn_background_task(app, execute_stream(app, run2, req.question))
                    tasks.append(t2)
                    await run2.first_chunk_event.wait()
                    if run2.ok:
                        winner = run2
            else:
                w1.cancel()
                runs.append(run2)
                t2 = spawn_background_task(app, execute_stream(app, run2, req.question))
                tasks.append(t2)

                e1 = asyncio.create_task(run1.first_chunk_event.wait())
                e2 = asyncio.create_task(run2.first_chunk_event.wait())
                done_first, pending = await asyncio.wait({e1, e2}, return_when=asyncio.FIRST_COMPLETED)
                first_ev = next(iter(done_first))
                other_ev = next(iter(pending))
                first_run = run1 if first_ev is e1 else run2
                other_run = run2 if first_ev is e1 else run1

                if first_run.ok:
                    other_ev.cancel()
                    winner = first_run
                else:
                    await other_ev
                    if other_run.ok:
                        winner = other_run

            if winner is None:
                status = "error"
                yield f"data: {json.dumps({'error': 'Both models failed'})}\n\n"
                yield "data: [DONE]\n\n"
                return

            while True:
                piece = await winner.chunk_queue.get()
                if piece is None:
                    break
                yield f"data: {json.dumps({'text': piece})}\n\n"

            if winner.completed_cleanly:
                yield "data: [DONE]\n\n"
                if is_cacheable(winner.finish_reason, winner.completed_cleanly, winner.text):
                    set_cached_answer(app, req.question, winner.text, settings.cache_seconds)
            else:
                status = "error"
                yield "data: [DONE]\n\n"
        except (asyncio.CancelledError, GeneratorExit):
            status = "client_disconnected"
            raise
        finally:
            if not finalized:
                finalized = True
                fin_task = spawn_background_task(
                    app,
                    _finalize_runs(app, settings, req.question, True, runs, tasks, winner, status),
                )
                if status != "client_disconnected" and all(t.done() for t in tasks):
                    await fin_task

    return StreamingResponse(event_stream(), media_type="text/event-stream")


app = create_app()
