from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import os
import threading
import time
from typing import Any, AsyncIterator, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from google import genai
from pydantic import BaseModel


@dataclass
class Settings:
    first_model: str = "gemini-2.5-flash"
    second_model: str = "gemini-2.5-pro"
    first_price_in: float = 0.0
    first_price_out: float = 0.0
    second_price_in: float = 0.0
    second_price_out: float = 0.0
    cache_seconds: float = 3600.0
    log_file: str = "requests.jsonl"
    hedge_delay: float = 2.0

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            first_model=os.environ.get("FIRST_MODEL") or "gemini-2.5-flash",
            second_model=os.environ.get("SECOND_MODEL") or "gemini-2.5-pro",
            first_price_in=float(os.environ.get("FIRST_PRICE_IN") or 0.0),
            first_price_out=float(os.environ.get("FIRST_PRICE_OUT") or 0.0),
            second_price_in=float(os.environ.get("SECOND_PRICE_IN") or 0.0),
            second_price_out=float(os.environ.get("SECOND_PRICE_OUT") or 0.0),
            cache_seconds=float(os.environ.get("CACHE_SECONDS") or 3600.0),
            log_file=os.environ.get("LOG_FILE") or "requests.jsonl",
            hedge_delay=float(os.environ.get("HEDGE_DELAY") or 2.0),
        )


def calculate_cost(usage_metadata: Any, price_in: float, price_out: float) -> float:
    if usage_metadata is None:
        return 0.0
    in_tokens = getattr(usage_metadata, "prompt_token_count", None) or 0
    out_tokens = getattr(usage_metadata, "candidates_token_count", None) or 0
    thoughts_tokens = getattr(usage_metadata, "thoughts_token_count", None) or 0
    total_out = out_tokens + thoughts_tokens
    return (in_tokens * price_in + total_out * price_out) / 1_000_000.0


def extract_finish_reason(response: Any) -> Optional[str]:
    candidates = getattr(response, "candidates", None)
    if not candidates:
        return None
    reason = getattr(candidates[0], "finish_reason", None)
    if reason is None:
        return None
    return getattr(reason, "value", reason)


def extract_block_reason(response: Any) -> Optional[Any]:
    prompt_feedback = getattr(response, "prompt_feedback", None)
    if prompt_feedback is None:
        return None
    return getattr(prompt_feedback, "block_reason", None)


def safe_text(response: Any) -> Optional[str]:
    try:
        return getattr(response, "text", None)
    except Exception:
        return None


@dataclass
class ModelResult:
    ok: bool
    model: str
    text: str = ""
    finish_reason: Optional[str] = None
    cost_usd: float = 0.0
    error: Optional[BaseException] = None


class StreamRunner:
    """Runs a synchronous generate_content_stream iterator in a background thread."""

    def __init__(
        self,
        service: "AnswerService",
        model: str,
        price_in: float,
        price_out: float,
        question: str,
        loop: asyncio.AbstractEventLoop,
    ) -> None:
        self.service = service
        self.model = model
        self.price_in = price_in
        self.price_out = price_out
        self.question = question
        self.loop = loop
        self.queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
        self.finished_event = asyncio.Event()
        self.cost_usd: float = 0.0
        self.error: Optional[BaseException] = None
        self.finish_reason: Optional[str] = None
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def _put(self, item: tuple[str, Any]) -> None:
        if not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self.queue.put_nowait, item)

    def _mark_finished(self) -> None:
        if not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self.finished_event.set)

    def _run(self) -> None:
        last_usage = None
        last_finish_reason: Optional[str] = None
        try:
            stream = self.service.client.models.generate_content_stream(
                model=self.model,
                contents=self.question,
            )
            for chunk in stream:
                usage = getattr(chunk, "usage_metadata", None)
                if usage is not None:
                    last_usage = usage
                reason = extract_finish_reason(chunk)
                if reason is not None:
                    last_finish_reason = reason
                block_reason = extract_block_reason(chunk)
                if block_reason is not None:
                    raise RuntimeError(f"Model {self.model} blocked prompt: {block_reason}")
                text = safe_text(chunk)
                if text:
                    self._put(("chunk", (text, last_finish_reason)))
            self.finish_reason = last_finish_reason
            self._put(("done", last_finish_reason))
        except BaseException as exc:
            self.error = exc
            self._put(("error", exc))
        finally:
            cost = calculate_cost(last_usage, self.price_in, self.price_out)
            self.cost_usd = cost
            self.service._add_cost(cost)
            self._mark_finished()

    async def wait_first_chunk(self) -> tuple[bool, Optional[str], Optional[str]]:
        while True:
            kind, payload = await self.queue.get()
            if kind == "chunk":
                text, reason = payload
                if text:
                    return True, text, reason
            elif kind == "done":
                return False, None, payload
            elif kind == "error":
                return False, None, None


class AnswerService:
    def __init__(self, settings: Settings, client: Optional[Any] = None) -> None:
        self.settings = settings
        self._client = client
        self._lock = threading.Lock()
        self._log_lock = threading.Lock()
        self._total_cost_usd: float = 0.0
        self._cache: dict[str, tuple[str, float]] = {}
        self._background_tasks: set[asyncio.Task[Any]] = set()

    @property
    def client(self) -> Any:
        if self._client is None:
            self._client = genai.Client()
        return self._client

    @property
    def total_cost_usd(self) -> float:
        with self._lock:
            return self._total_cost_usd

    def _add_cost(self, amount: float) -> None:
        if amount <= 0.0:
            return
        with self._lock:
            self._total_cost_usd += amount

    def get_cached(self, question: str) -> Optional[str]:
        with self._lock:
            entry = self._cache.get(question)
            if entry is None:
                return None
            answer, expires_at = entry
            if time.monotonic() >= expires_at:
                self._cache.pop(question, None)
                return None
            return answer

    def set_cached(self, question: str, answer: str) -> None:
        if self.settings.cache_seconds <= 0:
            return
        with self._lock:
            self._cache[question] = (
                answer,
                time.monotonic() + self.settings.cache_seconds,
            )

    def write_log(self, entry: dict[str, Any]) -> None:
        log_path = self.settings.log_file
        if not log_path:
            return
        parent = os.path.dirname(log_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        line = json.dumps(entry, ensure_ascii=False) + "\n"
        with self._log_lock:
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(line)

    def _spawn_background(self, coro: Any) -> asyncio.Task[Any]:
        task = asyncio.create_task(coro)
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
        return task

    async def drain(self) -> None:
        while self._background_tasks:
            pending = list(self._background_tasks)
            await asyncio.gather(*pending, return_exceptions=True)

    def _model_spec(self, which: int) -> tuple[str, float, float]:
        if which == 1:
            return (
                self.settings.first_model,
                self.settings.first_price_in,
                self.settings.first_price_out,
            )
        return (
            self.settings.second_model,
            self.settings.second_price_in,
            self.settings.second_price_out,
        )

    async def _call_non_stream(self, which: int, question: str) -> ModelResult:
        model, price_in, price_out = self._model_spec(which)
        try:
            response = await asyncio.to_thread(
                self.client.models.generate_content,
                model=model,
                contents=question,
            )
        except BaseException as exc:
            return ModelResult(ok=False, model=model, cost_usd=0.0, error=exc)

        cost = calculate_cost(
            getattr(response, "usage_metadata", None),
            price_in,
            price_out,
        )
        self._add_cost(cost)

        block_reason = extract_block_reason(response)
        text = safe_text(response)
        finish_reason = extract_finish_reason(response)

        if block_reason is not None or text is None:
            return ModelResult(
                ok=False,
                model=model,
                cost_usd=cost,
                finish_reason=finish_reason,
                error=RuntimeError(f"Model {model} blocked or returned no text"),
            )

        return ModelResult(
            ok=True,
            model=model,
            text=text,
            finish_reason=finish_reason,
            cost_usd=cost,
        )

    async def _finalize_non_stream_log(
        self,
        tasks: list[asyncio.Task[ModelResult]],
        question: str,
        winner_model: Optional[str],
        status: str,
    ) -> None:
        results = await asyncio.gather(*tasks, return_exceptions=True)
        total_cost = 0.0
        models_called: list[str] = []
        for res in results:
            if isinstance(res, ModelResult):
                total_cost += res.cost_usd
                models_called.append(res.model)
        self.write_log(
            {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "question": question,
                "stream": False,
                "cached": False,
                "model": winner_model,
                "models_called": models_called,
                "cost_usd": total_cost,
                "status": status,
            }
        )

    async def ask_non_stream(self, question: str) -> str:
        cached = self.get_cached(question)
        if cached is not None:
            self.write_log(
                {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "question": question,
                    "stream": False,
                    "cached": True,
                    "model": None,
                    "models_called": [],
                    "cost_usd": 0.0,
                    "status": "ok",
                }
            )
            return cached

        task1 = asyncio.create_task(self._call_non_stream(1, question))
        launched: list[asyncio.Task[ModelResult]] = [task1]
        logged = False

        try:
            done, _ = await asyncio.wait({task1}, timeout=self.settings.hedge_delay)
            if task1 in done:
                res1 = task1.result()
                if res1.ok:
                    if res1.finish_reason == "STOP":
                        self.set_cached(question, res1.text)
                    await self._finalize_non_stream_log(
                        launched, question, res1.model, "ok"
                    )
                    logged = True
                    return res1.text

            # Either task1 timed out or failed: launch second model too, keep task1 running.
            task2 = asyncio.create_task(self._call_non_stream(2, question))
            launched.append(task2)

            pending: set[asyncio.Task[ModelResult]] = {
                t for t in launched if not t.done()
            }
            winner: Optional[ModelResult] = None

            while pending:
                done_now, pending = await asyncio.wait(
                    pending, return_when=asyncio.FIRST_COMPLETED
                )
                for t in done_now:
                    res = t.result()
                    if res.ok and winner is None:
                        winner = res
                        break
                if winner is not None:
                    break

            if winner is not None:
                if winner.finish_reason == "STOP":
                    self.set_cached(question, winner.text)
                if pending:
                    self._spawn_background(
                        self._finalize_non_stream_log(
                            launched, question, winner.model, "ok"
                        )
                    )
                else:
                    await self._finalize_non_stream_log(
                        launched, question, winner.model, "ok"
                    )
                logged = True
                return winner.text

            await self._finalize_non_stream_log(launched, question, None, "error")
            logged = True
            raise HTTPException(status_code=502, detail="Both models failed")
        finally:
            if not logged:
                self._spawn_background(
                    self._finalize_non_stream_log(
                        launched, question, None, "disconnected"
                    )
                )

    async def _finalize_stream_log(
        self,
        runners: list[StreamRunner],
        question: str,
        winner_model: Optional[str],
        status: str,
    ) -> None:
        for r in runners:
            await r.finished_event.wait()
        total_cost = sum(r.cost_usd for r in runners)
        self.write_log(
            {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "question": question,
                "stream": True,
                "cached": False,
                "model": winner_model,
                "models_called": [r.model for r in runners],
                "cost_usd": total_cost,
                "status": status,
            }
        )

    async def ask_stream(self, question: str) -> AsyncIterator[str]:
        cached = self.get_cached(question)
        if cached is not None:
            self.write_log(
                {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "question": question,
                    "stream": True,
                    "cached": True,
                    "model": None,
                    "models_called": [],
                    "cost_usd": 0.0,
                    "status": "ok",
                }
            )
            yield f"data: {json.dumps({'text': cached})}\n\n"
            yield "data: [DONE]\n\n"
            return

        loop = asyncio.get_running_loop()
        m1, p1_in, p1_out = self._model_spec(1)
        runner1 = StreamRunner(self, m1, p1_in, p1_out, question, loop)
        runner1.start()
        launched: list[StreamRunner] = [runner1]

        winner_runner: Optional[StreamRunner] = None
        first_text: Optional[str] = None
        last_finish_reason: Optional[str] = None
        status = "disconnected"
        wait_tasks: list[asyncio.Task[Any]] = []

        try:
            t1 = asyncio.create_task(runner1.wait_first_chunk())
            wait_tasks.append(t1)
            done, _ = await asyncio.wait({t1}, timeout=self.settings.hedge_delay)

            if t1 in done:
                ok, text, reason = t1.result()
                if ok and text is not None:
                    winner_runner = runner1
                    first_text = text
                    last_finish_reason = reason

            if winner_runner is None:
                m2, p2_in, p2_out = self._model_spec(2)
                runner2 = StreamRunner(self, m2, p2_in, p2_out, question, loop)
                runner2.start()
                launched.append(runner2)
                t2 = asyncio.create_task(runner2.wait_first_chunk())
                wait_tasks.append(t2)

                pending_map: dict[asyncio.Task[Any], StreamRunner] = {}
                if not t1.done():
                    pending_map[t1] = runner1
                pending_map[t2] = runner2

                while pending_map:
                    done_now, _ = await asyncio.wait(
                        set(pending_map.keys()),
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    for t in done_now:
                        r = pending_map.pop(t)
                        ok, text, reason = t.result()
                        if ok and text is not None and winner_runner is None:
                            winner_runner = r
                            first_text = text
                            last_finish_reason = reason
                    if winner_runner is not None:
                        break

            for t in wait_tasks:
                if not t.done():
                    t.cancel()

            if winner_runner is None or first_text is None:
                status = "error"
                yield f"data: {json.dumps({'error': 'Both models failed'})}\n\n"
                yield "data: [DONE]\n\n"
                return

            chunks: list[str] = [first_text]
            yield f"data: {json.dumps({'text': first_text})}\n\n"

            stream_failed = False
            while True:
                kind, payload = await winner_runner.queue.get()
                if kind == "chunk":
                    text, reason = payload
                    if reason is not None:
                        last_finish_reason = reason
                    if text:
                        chunks.append(text)
                        yield f"data: {json.dumps({'text': text})}\n\n"
                elif kind == "done":
                    if payload is not None:
                        last_finish_reason = payload
                    break
                elif kind == "error":
                    stream_failed = True
                    break

            if stream_failed:
                status = "error"
            else:
                status = "ok"
                if last_finish_reason == "STOP":
                    self.set_cached(question, "".join(chunks))

            yield "data: [DONE]\n\n"
        finally:
            for t in wait_tasks:
                if not t.done():
                    t.cancel()
            winner_model = winner_runner.model if winner_runner is not None else None
            self._spawn_background(
                self._finalize_stream_log(launched, question, winner_model, status)
            )


class AskRequest(BaseModel):
    question: str
    stream: bool = False


def create_app(
    settings: Optional[Settings] = None,
    client: Optional[Any] = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if app.state.service is None:
            app.state.service = AnswerService(
                settings or Settings.from_env(),
                client=client,
            )
        try:
            yield
        finally:
            if app.state.service is not None:
                await app.state.service.drain()

    app = FastAPI(lifespan=lifespan)
    app.state.service = (
        AnswerService(settings, client=client) if settings is not None else None
    )

    def get_service() -> AnswerService:
        if app.state.service is None:
            app.state.service = AnswerService(Settings.from_env(), client=client)
        return app.state.service

    @app.post("/ask")
    async def ask(req: AskRequest) -> Any:
        service = get_service()
        if req.stream:
            return StreamingResponse(
                service.ask_stream(req.question),
                media_type="text/event-stream",
            )
        answer = await service.ask_non_stream(req.question)
        return {"answer": answer}

    @app.get("/stats")
    async def stats() -> dict[str, float]:
        service = get_service()
        return {"total_cost_usd": service.total_cost_usd}

    return app


app = create_app()
