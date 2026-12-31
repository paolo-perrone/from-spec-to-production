from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import threading
import time
from typing import Any, AsyncIterator, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from google import genai
from google.genai import types
from pydantic import BaseModel


@dataclass
class Settings:
    first_model: str = ""
    second_model: str = ""
    first_price_in: float = 0.0
    first_price_out: float = 0.0
    second_price_in: float = 0.0
    second_price_out: float = 0.0
    cache_seconds: float = 3600.0
    log_file: Optional[str] = None
    hedge_delay_seconds: float = 2.0

    @classmethod
    def from_env(cls) -> "Settings":
        def _float_env(name: str, default: float) -> float:
            raw = os.environ.get(name)
            if raw is None or raw.strip() == "":
                return default
            return float(raw)

        log_file = os.environ.get("LOG_FILE")
        if log_file is not None and log_file.strip() == "":
            log_file = None

        return cls(
            first_model=os.environ.get("FIRST_MODEL", ""),
            second_model=os.environ.get("SECOND_MODEL", ""),
            first_price_in=_float_env("FIRST_PRICE_IN", 0.0),
            first_price_out=_float_env("FIRST_PRICE_OUT", 0.0),
            second_price_in=_float_env("SECOND_PRICE_IN", 0.0),
            second_price_out=_float_env("SECOND_PRICE_OUT", 0.0),
            cache_seconds=_float_env("CACHE_SECONDS", 3600.0),
            log_file=log_file,
            hedge_delay_seconds=2.0,
        )


@dataclass
class CacheEntry:
    answer: str
    expires_at: float


class AnswerCache:
    def __init__(self, ttl_seconds: float) -> None:
        self._ttl_seconds = ttl_seconds
        self._entries: dict[str, CacheEntry] = {}

    def get(self, question: str) -> Optional[str]:
        if self._ttl_seconds <= 0:
            return None
        entry = self._entries.get(question)
        if entry is None:
            return None
        if time.monotonic() < entry.expires_at:
            return entry.answer
        # Leave cleanup safe against concurrent lookups on expiration.
        if self._entries.get(question) is entry:
            self._entries.pop(question, None)
        return None

    def set(self, question: str, answer: str) -> None:
        if self._ttl_seconds <= 0:
            return
        self._entries[question] = CacheEntry(
            answer=answer,
            expires_at=time.monotonic() + self._ttl_seconds,
        )


class UsageAccumulator:
    def __init__(self) -> None:
        self.prompt_tokens: int = 0
        self.output_tokens: int = 0

    def update(self, response: Any) -> None:
        usage = getattr(response, "usage_metadata", None)
        if usage is None:
            return
        pt = getattr(usage, "prompt_token_count", None)
        if pt is not None:
            self.prompt_tokens = max(self.prompt_tokens, int(pt))
        ct = getattr(usage, "candidates_token_count", None)
        tt = getattr(usage, "thoughts_token_count", None)
        if ct is not None or tt is not None:
            out = (int(ct) if ct is not None else 0) + (
                int(tt) if tt is not None else 0
            )
            self.output_tokens = max(self.output_tokens, out)

    def cost_usd(self, price_in: float, price_out: float) -> float:
        return (
            self.prompt_tokens * price_in + self.output_tokens * price_out
        ) / 1_000_000.0


class StatsTracker:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._total_cost_usd: float = 0.0

    def add_cost(self, cost_usd: float) -> None:
        if cost_usd <= 0.0:
            return
        with self._lock:
            self._total_cost_usd += cost_usd

    @property
    def total_cost_usd(self) -> float:
        with self._lock:
            return self._total_cost_usd


class CostLogger:
    def __init__(self, log_file: Optional[str]) -> None:
        self._log_file = log_file
        self._lock = threading.Lock()

    def log(
        self,
        *,
        question: str,
        stream: bool,
        cached: bool,
        model: Optional[str],
        cost_usd: float,
        ok: bool,
    ) -> None:
        if not self._log_file:
            return
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "question": question,
            "stream": stream,
            "cached": cached,
            "model": model,
            "cost_usd": cost_usd,
            "ok": ok,
        }
        line = json.dumps(record) + "\n"
        path = Path(self._log_file)
        with self._lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write(line)
                f.flush()


_BLOCK_FINISH_REASONS = {
    "SAFETY",
    "RECITATION",
    "BLOCKLIST",
    "PROHIBITED_CONTENT",
    "SPII",
    "MODEL_ARMOR",
    "IMAGE_SAFETY",
    "IMAGE_PROHIBITED_CONTENT",
    "IMAGE_RECITATION",
}


def _normalize_enum_name(val: Any) -> Optional[str]:
    if val is None:
        return None
    if hasattr(val, "name"):
        return str(val.name)
    s = str(val)
    if "." in s:
        s = s.rsplit(".", 1)[-1]
    return s


def extract_finish_reason(response: Any) -> Optional[str]:
    candidates = getattr(response, "candidates", None)
    if not candidates:
        return None
    return _normalize_enum_name(getattr(candidates[0], "finish_reason", None))


def is_finish_reason_cut_off(finish_reason: Optional[str]) -> bool:
    if finish_reason is None:
        return False
    return finish_reason not in ("STOP", "FINISH_REASON_UNSPECIFIED")


def is_prompt_blocked(response: Any) -> bool:
    prompt_feedback = getattr(response, "prompt_feedback", None)
    if prompt_feedback is not None:
        block_reason = _normalize_enum_name(
            getattr(prompt_feedback, "block_reason", None)
        )
        if block_reason and block_reason != "BLOCKED_REASON_UNSPECIFIED":
            return True
    return False


def extract_text(response: Any) -> Optional[str]:
    try:
        text = getattr(response, "text", None)
    except Exception:
        text = None
    if text is not None:
        return str(text)
    candidates = getattr(response, "candidates", None)
    if not candidates:
        return None
    content = getattr(candidates[0], "content", None)
    if content is None:
        return None
    parts = getattr(content, "parts", None)
    if not parts:
        return None
    pieces: list[str] = []
    for part in parts:
        part_text = getattr(part, "text", None)
        if part_text:
            pieces.append(str(part_text))
    return "".join(pieces) if pieces else None


@dataclass
class ModelCallResult:
    model: str
    answer: Optional[str] = None
    finish_reason: Optional[str] = None
    cost_usd: float = 0.0
    ok: bool = False
    cacheable: bool = False
    error: Optional[Exception] = None


@dataclass
class NonStreamJob:
    winner_ready: asyncio.Event = field(default_factory=asyncio.Event)
    caller_disconnected: asyncio.Event = field(default_factory=asyncio.Event)
    winner: Optional[ModelCallResult] = None
    all_failed: bool = False
    done_task: Optional[asyncio.Task[None]] = None


@dataclass(eq=False)
class StreamAttempt:
    model: str
    price_in: float
    price_out: float
    first_chunk_event: asyncio.Event = field(default_factory=asyncio.Event)
    queue: asyncio.Queue[Optional[str]] = field(default_factory=asyncio.Queue)
    full_text_parts: list[str] = field(default_factory=list)
    has_text: bool = False
    failed: bool = False
    stream_interrupted: bool = False
    finish_reason: Optional[str] = None
    cost_usd: float = 0.0
    error: Optional[Exception] = None


@dataclass
class StreamJob:
    winner_ready: asyncio.Event = field(default_factory=asyncio.Event)
    winner_finalized: asyncio.Event = field(default_factory=asyncio.Event)
    caller_disconnected: asyncio.Event = field(default_factory=asyncio.Event)
    winner: Optional[StreamAttempt] = None
    all_failed: bool = False
    done_task: Optional[asyncio.Task[None]] = None


class AnswerService:
    def __init__(
        self,
        settings: Settings,
        client: Optional[Any] = None,
    ) -> None:
        self.settings = settings
        self._client = client
        self.cache = AnswerCache(settings.cache_seconds)
        self.stats = StatsTracker()
        self.logger = CostLogger(settings.log_file)
        self._background_tasks: set[asyncio.Task[Any]] = set()

    def _get_client(self) -> Any:
        if self._client is None:
            self._client = genai.Client()
        return self._client

    def _track_task(self, task: asyncio.Task[Any]) -> asyncio.Task[Any]:
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
        return task

    async def drain_background_tasks(self) -> None:
        while self._background_tasks:
            tasks = list(self._background_tasks)
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _call_model_once(
        self,
        model: str,
        price_in: float,
        price_out: float,
        question: str,
    ) -> ModelCallResult:
        usage = UsageAccumulator()
        result = ModelCallResult(model=model)
        try:
            client = self._get_client()
            response = await client.aio.models.generate_content(
                model=model,
                contents=question,
            )
            usage.update(response)
            finish_reason = extract_finish_reason(response)
            result.finish_reason = finish_reason

            if is_prompt_blocked(response):
                result.ok = False
            else:
                text = extract_text(response)
                if text is None or (
                    text == "" and finish_reason in _BLOCK_FINISH_REASONS
                ):
                    result.ok = False
                elif text == "" and not getattr(response, "candidates", None):
                    result.ok = False
                else:
                    result.answer = text
                    result.ok = True
                    result.cacheable = not is_finish_reason_cut_off(
                        finish_reason
                    )
        except Exception as exc:
            result.error = exc
            result.ok = False
        finally:
            result.cost_usd = usage.cost_usd(price_in, price_out)
            self.stats.add_cost(result.cost_usd)
        return result

    async def _run_stream_attempt(
        self,
        attempt: StreamAttempt,
        question: str,
    ) -> None:
        usage = UsageAccumulator()
        try:
            client = self._get_client()
            stream = await client.aio.models.generate_content_stream(
                model=attempt.model,
                contents=question,
            )
            async for chunk in stream:
                usage.update(chunk)
                if is_prompt_blocked(chunk):
                    if not attempt.has_text:
                        attempt.failed = True
                    break
                fr = extract_finish_reason(chunk)
                if fr is not None:
                    attempt.finish_reason = fr
                text = extract_text(chunk)
                if text:
                    attempt.has_text = True
                    attempt.full_text_parts.append(text)
                    await attempt.queue.put(text)
                    attempt.first_chunk_event.set()
            if not attempt.has_text:
                attempt.failed = True
        except Exception as exc:
            attempt.error = exc
            if not attempt.has_text:
                attempt.failed = True
            else:
                attempt.stream_interrupted = True
        finally:
            attempt.cost_usd = usage.cost_usd(
                attempt.price_in, attempt.price_out
            )
            self.stats.add_cost(attempt.cost_usd)
            await attempt.queue.put(None)
            attempt.first_chunk_event.set()

    def start_non_streaming(self, question: str) -> NonStreamJob:
        job = NonStreamJob()

        async def _runner() -> None:
            started: list[asyncio.Task[ModelCallResult]] = []
            logged = False

            def _write_log() -> None:
                nonlocal logged
                if logged:
                    return
                logged = True
                total_cost = sum(
                    t.result().cost_usd
                    for t in started
                    if t.done() and not t.cancelled() and t.exception() is None
                )
                self.logger.log(
                    question=question,
                    stream=False,
                    cached=False,
                    model=job.winner.model if job.winner else None,
                    cost_usd=total_cost,
                    ok=job.winner is not None,
                )

            try:
                t1 = asyncio.create_task(
                    self._call_model_once(
                        self.settings.first_model,
                        self.settings.first_price_in,
                        self.settings.first_price_out,
                        question,
                    )
                )
                started.append(t1)

                done, _ = await asyncio.wait(
                    {t1}, timeout=self.settings.hedge_delay_seconds
                )

                if t1 in done:
                    res1 = t1.result()
                    if res1.ok:
                        if res1.cacheable and res1.answer is not None:
                            self.cache.set(question, res1.answer)
                        job.winner = res1
                        _write_log()
                        job.winner_ready.set()
                    elif (
                        not job.caller_disconnected.is_set()
                        and self.settings.second_model
                    ):
                        t2 = asyncio.create_task(
                            self._call_model_once(
                                self.settings.second_model,
                                self.settings.second_price_in,
                                self.settings.second_price_out,
                                question,
                            )
                        )
                        started.append(t2)
                        res2 = await t2
                        if res2.ok:
                            if res2.cacheable and res2.answer is not None:
                                self.cache.set(question, res2.answer)
                            job.winner = res2
                        else:
                            job.all_failed = True
                        _write_log()
                        job.winner_ready.set()
                    else:
                        job.all_failed = True
                        _write_log()
                        job.winner_ready.set()
                else:
                    if (
                        job.caller_disconnected.is_set()
                        or not self.settings.second_model
                    ):
                        res1 = await t1
                        if res1.ok:
                            if res1.cacheable and res1.answer is not None:
                                self.cache.set(question, res1.answer)
                            job.winner = res1
                        else:
                            job.all_failed = True
                        _write_log()
                        job.winner_ready.set()
                    else:
                        t2 = asyncio.create_task(
                            self._call_model_once(
                                self.settings.second_model,
                                self.settings.second_price_in,
                                self.settings.second_price_out,
                                question,
                            )
                        )
                        started.append(t2)
                        pending: set[asyncio.Task[ModelCallResult]] = {t1, t2}
                        while pending:
                            done_now, pending = await asyncio.wait(
                                pending, return_when=asyncio.FIRST_COMPLETED
                            )
                            for task in done_now:
                                res = task.result()
                                if job.winner is None and res.ok:
                                    if res.cacheable and res.answer is not None:
                                        self.cache.set(question, res.answer)
                                    job.winner = res
                                    if not pending:
                                        _write_log()
                                    job.winner_ready.set()
                        if job.winner is None:
                            job.all_failed = True
                            _write_log()
                            job.winner_ready.set()
            finally:
                # Ensure all started model calls finish so their cost is counted.
                if started:
                    await asyncio.gather(*started, return_exceptions=True)
                _write_log()
                if not job.winner_ready.is_set():
                    job.all_failed = True
                    job.winner_ready.set()

        job.done_task = self._track_task(asyncio.create_task(_runner()))
        return job

    def start_streaming(self, question: str) -> StreamJob:
        job = StreamJob()

        async def _runner() -> None:
            attempts: list[StreamAttempt] = []
            tasks: dict[StreamAttempt, asyncio.Task[None]] = {}

            def _launch(
                model: str, price_in: float, price_out: float
            ) -> StreamAttempt:
                att = StreamAttempt(
                    model=model, price_in=price_in, price_out=price_out
                )
                attempts.append(att)
                tasks[att] = asyncio.create_task(
                    self._run_stream_attempt(att, question)
                )
                return att

            try:
                a1 = _launch(
                    self.settings.first_model,
                    self.settings.first_price_in,
                    self.settings.first_price_out,
                )

                wait1 = asyncio.create_task(a1.first_chunk_event.wait())
                done, _ = await asyncio.wait(
                    {wait1}, timeout=self.settings.hedge_delay_seconds
                )

                if wait1 in done:
                    if a1.has_text:
                        job.winner = a1
                        job.winner_ready.set()
                    elif (
                        not job.caller_disconnected.is_set()
                        and self.settings.second_model
                    ):
                        a2 = _launch(
                            self.settings.second_model,
                            self.settings.second_price_in,
                            self.settings.second_price_out,
                        )
                        await a2.first_chunk_event.wait()
                        if a2.has_text:
                            job.winner = a2
                        else:
                            job.all_failed = True
                        job.winner_ready.set()
                    else:
                        job.all_failed = True
                        job.winner_ready.set()
                else:
                    if (
                        job.caller_disconnected.is_set()
                        or not self.settings.second_model
                    ):
                        await wait1
                        if a1.has_text:
                            job.winner = a1
                        else:
                            job.all_failed = True
                        job.winner_ready.set()
                    else:
                        a2 = _launch(
                            self.settings.second_model,
                            self.settings.second_price_in,
                            self.settings.second_price_out,
                        )
                        wait2 = asyncio.create_task(a2.first_chunk_event.wait())
                        pending_waits = {wait1: a1, wait2: a2}
                        while pending_waits and job.winner is None:
                            done_w, _ = await asyncio.wait(
                                list(pending_waits.keys()),
                                return_when=asyncio.FIRST_COMPLETED,
                            )
                            for w in done_w:
                                att = pending_waits.pop(w)
                                if job.winner is None and att.has_text:
                                    job.winner = att
                                    job.winner_ready.set()
                        for w in pending_waits:
                            w.cancel()
                        if job.winner is None:
                            job.all_failed = True
                            job.winner_ready.set()

                # Wait for winner to finish so we can cache before [DONE].
                if job.winner is not None:
                    await tasks[job.winner]
                    if (
                        job.winner.has_text
                        and not job.winner.stream_interrupted
                        and not is_finish_reason_cut_off(
                            job.winner.finish_reason
                        )
                    ):
                        self.cache.set(
                            question, "".join(job.winner.full_text_parts)
                        )

                    other_tasks = [
                        t for att, t in tasks.items() if att is not job.winner
                    ]
                    if all(t.done() for t in other_tasks):
                        # All calls already finished: log before [DONE].
                        total_cost = sum(a.cost_usd for a in attempts)
                        self.logger.log(
                            question=question,
                            stream=True,
                            cached=False,
                            model=job.winner.model,
                            cost_usd=total_cost,
                            ok=not job.winner.stream_interrupted,
                        )
                        job.winner_finalized.set()
                        return

                    # Winner is done, let caller get [DONE] immediately while
                    # loser finishes in the background.
                    job.winner_finalized.set()

                # Wait for all remaining attempts (e.g. loser) to finish.
                if tasks:
                    await asyncio.gather(*tasks.values(), return_exceptions=True)

                total_cost = sum(a.cost_usd for a in attempts)
                self.logger.log(
                    question=question,
                    stream=True,
                    cached=False,
                    model=job.winner.model if job.winner else None,
                    cost_usd=total_cost,
                    ok=job.winner is not None
                    and not job.winner.stream_interrupted,
                )
            finally:
                if not job.winner_ready.is_set():
                    job.all_failed = True
                    job.winner_ready.set()
                if not job.winner_finalized.is_set():
                    job.winner_finalized.set()

        job.done_task = self._track_task(asyncio.create_task(_runner()))
        return job


class AskRequest(BaseModel):
    question: str
    stream: bool = False


def create_app(
    settings: Optional[Settings] = None,
    client: Optional[Any] = None,
) -> FastAPI:
    resolved_settings = settings if settings is not None else Settings.from_env()
    service = AnswerService(settings=resolved_settings, client=client)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        await service.drain_background_tasks()

    app = FastAPI(lifespan=lifespan)
    app.state.service = service

    @app.post("/ask")
    async def ask(req: AskRequest) -> Any:
        cached = service.cache.get(req.question)
        if cached is not None:
            service.logger.log(
                question=req.question,
                stream=req.stream,
                cached=True,
                model=None,
                cost_usd=0.0,
                ok=True,
            )
            if req.stream:

                async def _cached_stream() -> AsyncIterator[str]:
                    yield f"data: {json.dumps({'text': cached})}\n\n"
                    yield "data: [DONE]\n\n"

                return StreamingResponse(
                    _cached_stream(),
                    media_type="text/event-stream",
                    headers={"Cache-Control": "no-cache"},
                )
            return {"answer": cached}

        if not req.stream:
            job = service.start_non_streaming(req.question)
            try:
                await job.winner_ready.wait()
            except asyncio.CancelledError:
                job.caller_disconnected.set()
                raise

            if job.all_failed or job.winner is None or job.winner.answer is None:
                if job.done_task is not None:
                    await job.done_task
                raise HTTPException(
                    status_code=502, detail="Failed to get answer from models"
                )

            return {"answer": job.winner.answer}

        # Streaming path
        job = service.start_streaming(req.question)
        try:
            await job.winner_ready.wait()
        except asyncio.CancelledError:
            job.caller_disconnected.set()
            raise

        if job.all_failed or job.winner is None:
            if job.done_task is not None:
                await job.done_task
            raise HTTPException(
                status_code=502, detail="Failed to get answer from models"
            )

        winner = job.winner

        async def _sse_generator() -> AsyncIterator[str]:
            try:
                while True:
                    chunk = await winner.queue.get()
                    if chunk is None:
                        break
                    yield f"data: {json.dumps({'text': chunk})}\n\n"
                await job.winner_finalized.wait()
                if not winner.stream_interrupted:
                    yield "data: [DONE]\n\n"
            except (asyncio.CancelledError, GeneratorExit):
                job.caller_disconnected.set()
                raise

        return StreamingResponse(
            _sse_generator(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/stats")
    async def stats() -> dict[str, float]:
        return {"total_cost_usd": service.stats.total_cost_usd}

    return app


app = create_app()
