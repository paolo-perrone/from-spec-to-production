from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator, Callable

from google import genai
from google.genai import types


@dataclass
class Settings:
    first_model: str
    second_model: str
    first_price_in: float
    first_price_out: float
    second_price_in: float
    second_price_out: float
    cache_seconds: float = 3600.0
    log_file: str = ""
    hedge_delay_seconds: float = 2.0

    @classmethod
    def from_env(cls) -> Settings:
        cache_raw = os.environ.get("CACHE_SECONDS", "").strip()
        cache_seconds = float(cache_raw) if cache_raw else 3600.0
        return cls(
            first_model=os.environ.get("FIRST_MODEL", ""),
            second_model=os.environ.get("SECOND_MODEL", ""),
            first_price_in=float(os.environ.get("FIRST_PRICE_IN", "0") or 0),
            first_price_out=float(os.environ.get("FIRST_PRICE_OUT", "0") or 0),
            second_price_in=float(os.environ.get("SECOND_PRICE_IN", "0") or 0),
            second_price_out=float(os.environ.get("SECOND_PRICE_OUT", "0") or 0),
            cache_seconds=cache_seconds,
            log_file=os.environ.get("LOG_FILE", ""),
        )


@dataclass
class _CacheEntry:
    answer: str
    expires_at: float


class AnswerCache:
    """TTL cache keyed by question, safe under concurrent expiry."""

    def __init__(
        self,
        ttl_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl_seconds = ttl_seconds
        self._clock = clock
        self._entries: dict[str, _CacheEntry] = {}
        self._lock = threading.Lock()

    def get(self, question: str) -> str | None:
        with self._lock:
            entry = self._entries.get(question)
            if entry is None:
                return None
            if self._clock() >= entry.expires_at:
                self._entries.pop(question, None)
                return None
            return entry.answer

    def set(self, question: str, answer: str) -> None:
        if self._ttl_seconds <= 0:
            return
        with self._lock:
            self._entries[question] = _CacheEntry(
                answer=answer,
                expires_at=self._clock() + self._ttl_seconds,
            )


class CostTracker:
    """Tracks cumulative cost since startup and appends per-request JSON lines."""

    def __init__(self, log_file: str = "") -> None:
        self._log_file = log_file
        self._total_cost_usd: float = 0.0
        self._lock = threading.Lock()

    @property
    def total_cost_usd(self) -> float:
        with self._lock:
            return self._total_cost_usd

    def add_cost(self, cost_usd: float) -> None:
        if cost_usd <= 0.0:
            return
        with self._lock:
            self._total_cost_usd += cost_usd

    def log_request(
        self,
        *,
        question: str,
        stream: bool,
        cached: bool,
        model: str | None,
        cost_usd: float,
        status: str,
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
            "status": status,
        }
        line = json.dumps(record, ensure_ascii=False) + "\n"
        path = Path(self._log_file)
        with self._lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as fh:
                fh.write(line)
                fh.flush()


def calculate_cost(
    prompt_tokens: int,
    output_tokens: int,
    price_in_per_million: float,
    price_out_per_million: float,
) -> float:
    return (
        prompt_tokens * price_in_per_million
        + output_tokens * price_out_per_million
    ) / 1_000_000.0


def extract_usage(response: Any) -> tuple[int | None, int | None, int | None]:
    um = getattr(response, "usage_metadata", None)
    if um is None:
        return None, None, None
    return (
        getattr(um, "prompt_token_count", None),
        getattr(um, "candidates_token_count", None),
        getattr(um, "thoughts_token_count", None),
    )


def is_prompt_blocked(response: Any) -> bool:
    pf = getattr(response, "prompt_feedback", None)
    if pf is not None and getattr(pf, "block_reason", None) is not None:
        return True
    return False


def extract_finish_reason(response: Any) -> Any:
    candidates = getattr(response, "candidates", None)
    if not candidates:
        return None
    return getattr(candidates[0], "finish_reason", None)


def is_complete_finish_reason(finish_reason: Any) -> bool:
    if finish_reason is None:
        return False
    if finish_reason == types.FinishReason.STOP:
        return True
    if isinstance(finish_reason, str) and finish_reason.upper() == "STOP":
        return True
    if (
        getattr(finish_reason, "name", None) == "STOP"
        or getattr(finish_reason, "value", None) == "STOP"
    ):
        return True
    return False


def extract_text(response: Any) -> str | None:
    try:
        return response.text
    except Exception:
        return None


@dataclass
class CallResult:
    model: str
    text: str | None = None
    cacheable: bool = False
    cost_usd: float = 0.0
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and self.text is not None


@dataclass
class StreamRunner:
    model: str
    first_ready: asyncio.Event = field(default_factory=asyncio.Event)
    queue: asyncio.Queue[str | None] = field(default_factory=asyncio.Queue)
    has_answer: bool = False
    cacheable: bool = False
    cost_usd: float = 0.0
    error: str | None = None
    discard_chunks: bool = False
    chunks: list[str] = field(default_factory=list)
    done_task: asyncio.Task[None] | None = None


class AllModelsFailedError(RuntimeError):
    """Raised when neither model can produce an answer."""


class AnswerService:
    def __init__(
        self,
        settings: Settings,
        client: Any | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.settings = settings
        self._client = client
        self._owns_client = client is None
        self.cache = AnswerCache(ttl_seconds=settings.cache_seconds, clock=clock)
        self.costs = CostTracker(log_file=settings.log_file)
        self._background_tasks: set[asyncio.Task[Any]] = set()

    def _get_client(self) -> Any:
        if self._client is None:
            self._client = genai.Client()
        return self._client

    def _spawn(self, coro: Any) -> asyncio.Task[Any]:
        task = asyncio.create_task(coro)
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
        return task

    def _model_prices(self, which: int) -> tuple[str, float, float]:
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

    async def shutdown(self, timeout: float = 10.0) -> None:
        if self._background_tasks:
            pending = list(self._background_tasks)
            _, still_pending = await asyncio.wait(pending, timeout=timeout)
            for task in still_pending:
                task.cancel()
            if still_pending:
                await asyncio.gather(*still_pending, return_exceptions=True)

        if self._owns_client and self._client is not None:
            aio = getattr(self._client, "aio", None)
            if aio is not None and hasattr(aio, "aclose"):
                try:
                    await aio.aclose()
                except Exception:
                    pass
            if hasattr(self._client, "close"):
                try:
                    self._client.close()
                except Exception:
                    pass

    async def _call_model(self, which: int, question: str) -> CallResult:
        model, price_in, price_out = self._model_prices(which)
        prompt_tokens = 0
        candidates_tokens = 0
        thoughts_tokens = 0
        text: str | None = None
        cacheable = False
        error: str | None = None

        try:
            client = self._get_client()
            response = await client.aio.models.generate_content(
                model=model,
                contents=question,
            )
            p, c, th = extract_usage(response)
            if p is not None:
                prompt_tokens = p
            if c is not None:
                candidates_tokens = c
            if th is not None:
                thoughts_tokens = th

            finish_reason = extract_finish_reason(response)
            extracted_text = extract_text(response)

            if is_prompt_blocked(response) and not extracted_text:
                error = "prompt blocked"
            elif extracted_text is None or (
                extracted_text == "" and not is_complete_finish_reason(finish_reason)
            ):
                error = "empty or blocked response"
            else:
                text = extracted_text
                cacheable = is_complete_finish_reason(finish_reason)
        except Exception as exc:
            error = str(exc)
        finally:
            cost_usd = calculate_cost(
                prompt_tokens,
                candidates_tokens + thoughts_tokens,
                price_in,
                price_out,
            )
            self.costs.add_cost(cost_usd)

        return CallResult(
            model=model,
            text=text,
            cacheable=cacheable,
            cost_usd=cost_usd,
            error=error,
        )

    def _start_stream_runner(self, which: int, question: str) -> StreamRunner:
        model, price_in, price_out = self._model_prices(which)
        runner = StreamRunner(model=model)

        async def _consume() -> None:
            prompt_tokens = 0
            candidates_tokens = 0
            thoughts_tokens = 0
            finish_reason: Any = None
            try:
                client = self._get_client()
                stream = await client.aio.models.generate_content_stream(
                    model=model,
                    contents=question,
                )
                async for chunk in stream:
                    p, c, th = extract_usage(chunk)
                    if p is not None:
                        prompt_tokens = p
                    if c is not None:
                        candidates_tokens = c
                    if th is not None:
                        thoughts_tokens = th

                    fr = extract_finish_reason(chunk)
                    if fr is not None:
                        finish_reason = fr

                    if is_prompt_blocked(chunk) and not runner.has_answer:
                        runner.error = "prompt blocked"
                        break

                    piece = extract_text(chunk)
                    if piece:
                        if not runner.has_answer:
                            runner.has_answer = True
                            runner.first_ready.set()
                        runner.chunks.append(piece)
                        if not runner.discard_chunks:
                            await runner.queue.put(piece)

                if not runner.has_answer and runner.error is None:
                    if is_complete_finish_reason(finish_reason):
                        runner.has_answer = True
                    else:
                        runner.error = "empty or blocked response"
            except Exception as exc:
                runner.error = str(exc)
            finally:
                runner.cost_usd = calculate_cost(
                    prompt_tokens,
                    candidates_tokens + thoughts_tokens,
                    price_in,
                    price_out,
                )
                self.costs.add_cost(runner.cost_usd)
                runner.cacheable = (
                    runner.error is None
                    and runner.has_answer
                    and is_complete_finish_reason(finish_reason)
                )
                runner.first_ready.set()
                await runner.queue.put(None)

        runner.done_task = self._spawn(_consume())
        return runner

    async def _finalize_call_tasks_and_log(
        self,
        tasks: list[asyncio.Task[CallResult]],
        *,
        question: str,
        winner_model: str | None,
        status: str,
    ) -> None:
        results = await asyncio.gather(*tasks, return_exceptions=True)
        total_req_cost = 0.0
        for res in results:
            if isinstance(res, CallResult):
                total_req_cost += res.cost_usd
        self.costs.log_request(
            question=question,
            stream=False,
            cached=False,
            model=winner_model,
            cost_usd=total_req_cost,
            status=status,
        )

    async def _finalize_stream_runners_and_log(
        self,
        runners: list[StreamRunner],
        *,
        question: str,
        winner_model: str | None,
        status: str,
    ) -> None:
        tasks = [r.done_task for r in runners if r.done_task is not None]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        total_req_cost = sum(r.cost_usd for r in runners)
        self.costs.log_request(
            question=question,
            stream=True,
            cached=False,
            model=winner_model,
            cost_usd=total_req_cost,
            status=status,
        )

    async def ask(self, question: str) -> str:
        cached = self.cache.get(question)
        if cached is not None:
            self.costs.log_request(
                question=question,
                stream=False,
                cached=True,
                model=None,
                cost_usd=0.0,
                status="ok",
            )
            return cached

        started: list[asyncio.Task[CallResult]] = []
        logged = False
        winner: CallResult | None = None

        try:
            task1: asyncio.Task[CallResult] = self._spawn(
                self._call_model(1, question)
            )
            started.append(task1)

            done, pending = await asyncio.wait(
                {task1}, timeout=self.settings.hedge_delay_seconds
            )

            if done:
                res1 = task1.result()
                if res1.ok:
                    winner = res1
                else:
                    task2: asyncio.Task[CallResult] = self._spawn(
                        self._call_model(2, question)
                    )
                    started.append(task2)
                    await asyncio.wait({task2})
                    res2 = task2.result()
                    if res2.ok:
                        winner = res2
            else:
                task2 = self._spawn(self._call_model(2, question))
                started.append(task2)
                race_pending: set[asyncio.Task[CallResult]] = {task1, task2}
                while race_pending and winner is None:
                    race_done, race_pending = await asyncio.wait(
                        race_pending, return_when=asyncio.FIRST_COMPLETED
                    )
                    for finished_task in race_done:
                        res = finished_task.result()
                        if res.ok and winner is None:
                            winner = res

            if winner is not None and winner.text is not None:
                if winner.cacheable:
                    self.cache.set(question, winner.text)
                if all(t.done() for t in started):
                    total_req_cost = sum(t.result().cost_usd for t in started)
                    self.costs.log_request(
                        question=question,
                        stream=False,
                        cached=False,
                        model=winner.model,
                        cost_usd=total_req_cost,
                        status="ok",
                    )
                else:
                    self._spawn(
                        self._finalize_call_tasks_and_log(
                            started,
                            question=question,
                            winner_model=winner.model,
                            status="ok",
                        )
                    )
                logged = True
                return winner.text

            # Both models failed
            if all(t.done() for t in started):
                total_req_cost = sum(t.result().cost_usd for t in started)
                self.costs.log_request(
                    question=question,
                    stream=False,
                    cached=False,
                    model=None,
                    cost_usd=total_req_cost,
                    status="error",
                )
            else:
                self._spawn(
                    self._finalize_call_tasks_and_log(
                        started,
                        question=question,
                        winner_model=None,
                        status="error",
                    )
                )
            logged = True
            raise AllModelsFailedError("Both models failed to produce an answer")
        finally:
            if not logged and started:
                self._spawn(
                    self._finalize_call_tasks_and_log(
                        started,
                        question=question,
                        winner_model=winner.model if winner else None,
                        status="disconnected",
                    )
                )

    async def ask_stream(self, question: str) -> AsyncIterator[str]:
        cached = self.cache.get(question)
        if cached is not None:
            logged = False
            try:
                if cached:
                    yield f"data: {json.dumps({'text': cached}, ensure_ascii=False)}\n\n"
                self.costs.log_request(
                    question=question,
                    stream=True,
                    cached=True,
                    model=None,
                    cost_usd=0.0,
                    status="ok",
                )
                logged = True
                yield "data: [DONE]\n\n"
            finally:
                if not logged:
                    self.costs.log_request(
                        question=question,
                        stream=True,
                        cached=True,
                        model=None,
                        cost_usd=0.0,
                        status="disconnected",
                    )
            return

        runners: list[StreamRunner] = []
        winner: StreamRunner | None = None
        logged = False
        waiter_tasks: list[asyncio.Task[Any]] = []

        try:
            r1 = self._start_stream_runner(1, question)
            runners.append(r1)

            w1 = asyncio.create_task(r1.first_ready.wait())
            waiter_tasks.append(w1)
            done, _ = await asyncio.wait(
                {w1}, timeout=self.settings.hedge_delay_seconds
            )

            if done:
                if r1.has_answer:
                    winner = r1
                else:
                    r2 = self._start_stream_runner(2, question)
                    runners.append(r2)
                    w2 = asyncio.create_task(r2.first_ready.wait())
                    waiter_tasks.append(w2)
                    await asyncio.wait({w2})
                    if r2.has_answer:
                        winner = r2
            else:
                r2 = self._start_stream_runner(2, question)
                runners.append(r2)
                w2 = asyncio.create_task(r2.first_ready.wait())
                waiter_tasks.append(w2)

                waiter_to_runner = {w1: r1, w2: r2}
                race_pending: set[asyncio.Task[Any]] = {w1, w2}
                while race_pending and winner is None:
                    race_done, race_pending = await asyncio.wait(
                        race_pending, return_when=asyncio.FIRST_COMPLETED
                    )
                    for finished_w in race_done:
                        candidate = waiter_to_runner[finished_w]
                        if candidate.has_answer and winner is None:
                            winner = candidate

            for r in runners:
                if r is not winner:
                    r.discard_chunks = True

            if winner is None:
                if all(r.done_task is not None and r.done_task.done() for r in runners):
                    self.costs.log_request(
                        question=question,
                        stream=True,
                        cached=False,
                        model=None,
                        cost_usd=sum(r.cost_usd for r in runners),
                        status="error",
                    )
                else:
                    self._spawn(
                        self._finalize_stream_runners_and_log(
                            runners,
                            question=question,
                            winner_model=None,
                            status="error",
                        )
                    )
                logged = True
                yield f"data: {json.dumps({'error': 'Both models failed to produce an answer'})}\n\n"
                yield "data: [DONE]\n\n"
                return

            while True:
                piece = await winner.queue.get()
                if piece is None:
                    break
                yield f"data: {json.dumps({'text': piece}, ensure_ascii=False)}\n\n"

            if winner.done_task is not None:
                await asyncio.wait({winner.done_task})

            if winner.cacheable:
                self.cache.set(question, "".join(winner.chunks))

            status = "ok" if winner.error is None else "error"
            if all(r.done_task is not None and r.done_task.done() for r in runners):
                self.costs.log_request(
                    question=question,
                    stream=True,
                    cached=False,
                    model=winner.model,
                    cost_usd=sum(r.cost_usd for r in runners),
                    status=status,
                )
            else:
                self._spawn(
                    self._finalize_stream_runners_and_log(
                        runners,
                        question=question,
                        winner_model=winner.model,
                        status=status,
                    )
                )
            logged = True
            yield "data: [DONE]\n\n"
        finally:
            for wt in waiter_tasks:
                if not wt.done():
                    wt.cancel()
            for r in runners:
                r.discard_chunks = True
            if not logged and runners:
                self._spawn(
                    self._finalize_stream_runners_and_log(
                        runners,
                        question=question,
                        winner_model=winner.model if winner else None,
                        status="disconnected",
                    )
                )
