from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

from google import genai

from cache import TTLCache
from config import Config


def _enum_name(value: Any) -> str:
    if value is None:
        return ""
    return value.name if hasattr(value, "name") else str(value)


def is_prompt_blocked(response: Any) -> bool:
    pf = getattr(response, "prompt_feedback", None)
    if pf is None:
        return False
    br_name = _enum_name(getattr(pf, "block_reason", None))
    return br_name not in ("", "BLOCKED_REASON_UNSPECIFIED", "BlockedReason.BLOCKED_REASON_UNSPECIFIED")


def is_clean_stop(finish_reason: Any) -> bool:
    name = _enum_name(finish_reason)
    return name in ("STOP", "FinishReason.STOP")


def extract_text(response: Any) -> str | None:
    try:
        return response.text
    except Exception:
        return None


def extract_finish_reason(response: Any) -> Any:
    candidates = getattr(response, "candidates", None)
    if not candidates:
        return None
    return getattr(candidates[0], "finish_reason", None)


def compute_cost_usd(usage: Any, price_in: float, price_out: float) -> float:
    if usage is None:
        return 0.0
    prompt_tokens = getattr(usage, "prompt_token_count", None) or 0
    cand_tokens = getattr(usage, "candidates_token_count", None) or 0
    thought_tokens = getattr(usage, "thoughts_token_count", None) or 0
    output_tokens = cand_tokens + thought_tokens
    return (prompt_tokens * price_in + output_tokens * price_out) / 1_000_000.0


@dataclass
class ModelCallResult:
    model: str
    ok: bool
    text: str = ""
    cacheable: bool = False
    cost_usd: float = 0.0
    error: str | None = None


class StreamCall:
    """Runs a streaming Gemini call in a detached task so cost is always counted."""

    def __init__(
        self,
        service: AnswerService,
        model: str,
        price_in: float,
        price_out: float,
        question: str,
    ) -> None:
        self._service = service
        self.model = model
        self._price_in = price_in
        self._price_out = price_out
        self._question = question

        self.queue: asyncio.Queue[str | None] = asyncio.Queue()
        self.ready_event = asyncio.Event()
        self.discarded = False
        self.failed = False
        self.error: str | None = None
        self.cost_usd = 0.0
        self.cacheable = False
        self._pieces: list[str] = []
        self._cost_recorded = False

        self.task: asyncio.Task[None] = service._track_task(
            asyncio.create_task(self._run(), name=f"stream-{model}")
        )

    @property
    def full_text(self) -> str:
        return "".join(self._pieces)

    async def _run(self) -> None:
        last_usage: Any = None
        finish_reason: Any = None
        blocked = False
        saw_text = False
        saw_candidate = False
        errored = False

        try:
            client = self._service.get_client()
            stream = await client.aio.models.generate_content_stream(
                model=self.model,
                contents=self._question,
            )
            async for chunk in stream:
                usage = getattr(chunk, "usage_metadata", None)
                if usage is not None:
                    last_usage = usage

                if is_prompt_blocked(chunk):
                    blocked = True
                    continue

                candidates = getattr(chunk, "candidates", None)
                if candidates:
                    saw_candidate = True
                    fr = getattr(candidates[0], "finish_reason", None)
                    fr_name = _enum_name(fr)
                    if fr_name not in ("", "FINISH_REASON_UNSPECIFIED", "FinishReason.FINISH_REASON_UNSPECIFIED"):
                        finish_reason = fr

                text = extract_text(chunk)
                if text:
                    saw_text = True
                    if not self.discarded:
                        self._pieces.append(text)
                        self.queue.put_nowait(text)
                    if not self.ready_event.is_set():
                        self.ready_event.set()
        except Exception as exc:
            errored = True
            self.error = f"{type(exc).__name__}: {exc}"
        finally:
            self.cost_usd = compute_cost_usd(last_usage, self._price_in, self._price_out)
            if not self._cost_recorded:
                self._cost_recorded = True
                self._service.add_cost(self.cost_usd)

            # Determine if this stream failed before producing any answer
            if not saw_text:
                if errored or blocked or not saw_candidate or not is_clean_stop(finish_reason):
                    self.failed = True
                    if self.error is None:
                        self.error = "prompt_blocked" if blocked else "no_content"

            self.cacheable = (
                not errored
                and not blocked
                and not self.failed
                and is_clean_stop(finish_reason)
            )

            self.ready_event.set()
            self.queue.put_nowait(None)


class RequestTracker:
    """Tracks all model calls started for a single /ask request and logs once."""

    def __init__(self, service: AnswerService, question: str, stream: bool) -> None:
        self._service = service
        self._question = question
        self._stream = stream
        self._non_stream_tasks: list[asyncio.Task[ModelCallResult]] = []
        self.stream_calls: list[StreamCall] = []
        self._finalized = False
        self._winner_model: str | None = None

    def start_non_stream_call(
        self, model: str, price_in: float, price_out: float
    ) -> asyncio.Task[ModelCallResult]:
        task = self._service._track_task(
            asyncio.create_task(
                self._service._run_non_stream_call(
                    model=model,
                    price_in=price_in,
                    price_out=price_out,
                    question=self._question,
                ),
                name=f"call-{model}",
            )
        )
        self._non_stream_tasks.append(task)
        return task

    def start_stream_call(
        self, model: str, price_in: float, price_out: float
    ) -> StreamCall:
        sc = StreamCall(
            service=self._service,
            model=model,
            price_in=price_in,
            price_out=price_out,
            question=self._question,
        )
        self.stream_calls.append(sc)
        return sc

    def _all_tasks(self) -> list[asyncio.Task[Any]]:
        tasks: list[asyncio.Task[Any]] = list(self._non_stream_tasks)
        tasks.extend(sc.task for sc in self.stream_calls)
        return tasks

    def _compute_total_cost(self) -> float:
        total = 0.0
        for t in self._non_stream_tasks:
            if t.done() and not t.cancelled():
                exc = t.exception()
                if exc is None:
                    total += t.result().cost_usd
        for sc in self.stream_calls:
            total += sc.cost_usd
        return total

    def finish_request(self, winner_model: str | None = None) -> None:
        if self._finalized:
            return
        self._finalized = True
        if winner_model is not None:
            self._winner_model = winner_model

        for sc in self.stream_calls:
            sc.discarded = True

        tasks = self._all_tasks()
        if all(t.done() for t in tasks):
            self._write_log()
        else:
            self._service._track_task(
                asyncio.create_task(self._finalize_in_background(), name="finalize-log")
            )

    async def _finalize_in_background(self) -> None:
        tasks = self._all_tasks()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._write_log()

    def _write_log(self) -> None:
        cost_usd = self._compute_total_cost()
        self._service.log_request(
            cost_usd=cost_usd,
            cached=False,
            stream=self._stream,
            model=self._winner_model,
        )


class AllModelsFailedError(RuntimeError):
    """Raised when both models fail to produce an answer."""


class AnswerService:
    def __init__(
        self,
        config: Config,
        client: Any | None = None,
        clock: Any | None = None,
    ) -> None:
        self.config = config
        self._client = client
        self._owns_client = client is None
        self.cache = TTLCache(
            ttl_seconds=config.cache_seconds,
            clock=clock if clock is not None else time.monotonic,
        )
        self._total_cost_usd = 0.0
        self._cost_lock = threading.Lock()
        self._log_lock = threading.Lock()
        self._background_tasks: set[asyncio.Task[Any]] = set()

    @property
    def total_cost_usd(self) -> float:
        with self._cost_lock:
            return self._total_cost_usd

    def add_cost(self, cost_usd: float) -> None:
        if cost_usd == 0.0:
            return
        with self._cost_lock:
            self._total_cost_usd += cost_usd

    def get_client(self) -> Any:
        if self._client is None:
            self._client = genai.Client()
            self._owns_client = True
        return self._client

    def _track_task(self, task: asyncio.Task[Any]) -> asyncio.Task[Any]:
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
        return task

    def log_request(
        self,
        *,
        cost_usd: float,
        cached: bool,
        stream: bool,
        model: str | None = None,
    ) -> None:
        log_path = self.config.log_file
        if not log_path:
            return
        record = {
            "timestamp": time.time(),
            "cost_usd": cost_usd,
            "cached": cached,
            "stream": stream,
            "model": model,
        }
        line = json.dumps(record) + "\n"
        with self._log_lock:
            parent = os.path.dirname(log_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write(line)
                fh.flush()

    async def _run_non_stream_call(
        self,
        *,
        model: str,
        price_in: float,
        price_out: float,
        question: str,
    ) -> ModelCallResult:
        cost_usd = 0.0
        cost_recorded = False
        try:
            client = self.get_client()
            response = await client.aio.models.generate_content(
                model=model,
                contents=question,
            )
            usage = getattr(response, "usage_metadata", None)
            cost_usd = compute_cost_usd(usage, price_in, price_out)
            self.add_cost(cost_usd)
            cost_recorded = True

            if is_prompt_blocked(response):
                return ModelCallResult(
                    model=model,
                    ok=False,
                    cost_usd=cost_usd,
                    error="prompt_blocked",
                )

            candidates = getattr(response, "candidates", None)
            text = extract_text(response)
            finish_reason = extract_finish_reason(response)

            if not candidates or text is None:
                return ModelCallResult(
                    model=model,
                    ok=False,
                    cost_usd=cost_usd,
                    error="no_content",
                )

            return ModelCallResult(
                model=model,
                ok=True,
                text=text,
                cacheable=is_clean_stop(finish_reason),
                cost_usd=cost_usd,
            )
        except Exception as exc:
            if not cost_recorded and cost_usd > 0.0:
                self.add_cost(cost_usd)
            return ModelCallResult(
                model=model,
                ok=False,
                cost_usd=cost_usd,
                error=f"{type(exc).__name__}: {exc}",
            )

    async def ask(self, question: str) -> str:
        cached = self.cache.get(question)
        if cached is not None:
            self.log_request(cost_usd=0.0, cached=True, stream=False, model=None)
            return cached

        tracker = RequestTracker(self, question=question, stream=False)
        winner_model: str | None = None
        try:
            first_task = tracker.start_non_stream_call(
                self.config.first_model,
                self.config.first_price_in,
                self.config.first_price_out,
            )

            done, _ = await asyncio.wait(
                {first_task}, timeout=self.config.hedge_delay_seconds
            )

            if done:
                first_res = first_task.result()
                if first_res.ok:
                    winner_model = first_res.model
                    if first_res.cacheable:
                        self.cache.set(question, first_res.text)
                    return first_res.text

                # First model failed within hedge delay -> ask second model immediately
                second_task = tracker.start_non_stream_call(
                    self.config.second_model,
                    self.config.second_price_in,
                    self.config.second_price_out,
                )
                await asyncio.wait({second_task})
                second_res = second_task.result()
                if second_res.ok:
                    winner_model = second_res.model
                    if second_res.cacheable:
                        self.cache.set(question, second_res.text)
                    return second_res.text
                raise AllModelsFailedError(
                    f"Both models failed: first={first_res.error}, second={second_res.error}"
                )

            # Hedge delay elapsed with no answer yet -> start second model while first keeps running
            second_task = tracker.start_non_stream_call(
                self.config.second_model,
                self.config.second_price_in,
                self.config.second_price_out,
            )
            pending: set[asyncio.Task[ModelCallResult]] = {first_task, second_task}
            errors: list[str] = []

            while pending:
                done_now, pending = await asyncio.wait(
                    pending, return_when=asyncio.FIRST_COMPLETED
                )
                for task in done_now:
                    res = task.result()
                    if res.ok:
                        winner_model = res.model
                        if res.cacheable:
                            self.cache.set(question, res.text)
                        return res.text
                    errors.append(f"{res.model}={res.error}")

            raise AllModelsFailedError(f"Both models failed: {', '.join(errors)}")
        finally:
            tracker.finish_request(winner_model=winner_model)

    def start_stream(self, question: str) -> tuple[AsyncIterator[str], RequestTracker | None]:
        cached = self.cache.get(question)
        if cached is not None:
            self.log_request(cost_usd=0.0, cached=True, stream=True, model=None)
            return self._cached_stream_events(cached), None

        tracker = RequestTracker(self, question=question, stream=True)
        first_stream = tracker.start_stream_call(
            self.config.first_model,
            self.config.first_price_in,
            self.config.first_price_out,
        )
        return self._live_stream_events(question, tracker, first_stream), tracker

    async def _cached_stream_events(self, answer: str) -> AsyncIterator[str]:
        if answer:
            yield f"data: {json.dumps({'text': answer})}\n\n"
        yield "data: [DONE]\n\n"

    async def _live_stream_events(
        self,
        question: str,
        tracker: RequestTracker,
        first_stream: StreamCall,
    ) -> AsyncIterator[str]:
        winner: StreamCall | None = None
        try:
            ready_waiter = asyncio.create_task(first_stream.ready_event.wait())
            try:
                done, _ = await asyncio.wait(
                    {ready_waiter}, timeout=self.config.hedge_delay_seconds
                )
            finally:
                if not ready_waiter.done():
                    ready_waiter.cancel()

            if done:
                if not first_stream.failed:
                    winner = first_stream
                else:
                    second_stream = tracker.start_stream_call(
                        self.config.second_model,
                        self.config.second_price_in,
                        self.config.second_price_out,
                    )
                    second_waiter = asyncio.create_task(second_stream.ready_event.wait())
                    try:
                        await asyncio.wait({second_waiter})
                    finally:
                        if not second_waiter.done():
                            second_waiter.cancel()
                    if not second_stream.failed:
                        winner = second_stream
                    else:
                        second_stream.discarded = True
            else:
                # 2s elapsed with no words yet -> start second stream while first keeps running
                second_stream = tracker.start_stream_call(
                    self.config.second_model,
                    self.config.second_price_in,
                    self.config.second_price_out,
                )
                w1 = asyncio.create_task(first_stream.ready_event.wait())
                w2 = asyncio.create_task(second_stream.ready_event.wait())
                waiters = {w1: first_stream, w2: second_stream}
                pending: set[asyncio.Task[bool]] = {w1, w2}
                try:
                    while pending and winner is None:
                        done_w, pending = await asyncio.wait(
                            pending, return_when=asyncio.FIRST_COMPLETED
                        )
                        for w in done_w:
                            sc = waiters[w]
                            if not sc.failed:
                                winner = sc
                                break
                finally:
                    for w in pending:
                        w.cancel()

                for sc in (first_stream, second_stream):
                    if sc is not winner:
                        sc.discarded = True

            if winner is None:
                yield "data: [DONE]\n\n"
                return

            while True:
                piece = await winner.queue.get()
                if piece is None:
                    break
                yield f"data: {json.dumps({'text': piece})}\n\n"

            await asyncio.wait({winner.task})

            if winner.cacheable:
                self.cache.set(question, winner.full_text)

            yield "data: [DONE]\n\n"
        finally:
            for sc in tracker.stream_calls:
                sc.discarded = True
            tracker.finish_request(winner_model=winner.model if winner else None)

    async def wait_for_background_tasks(self, timeout: float = 30.0) -> None:
        while self._background_tasks:
            tasks = list(self._background_tasks)
            done, pending = await asyncio.wait(tasks, timeout=timeout)
            if not done and pending:
                break

    async def shutdown(self) -> None:
        await self.wait_for_background_tasks()
        if self._owns_client and self._client is not None:
            try:
                if hasattr(self._client, "aio") and hasattr(self._client.aio, "aclose"):
                    await self._client.aio.aclose()
            except Exception:
                pass
            try:
                if hasattr(self._client, "close"):
                    self._client.close()
            except Exception:
                pass
