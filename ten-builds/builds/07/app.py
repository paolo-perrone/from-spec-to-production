from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
import threading
import time
from typing import Any, AsyncIterator

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from google import genai
from pydantic import BaseModel


@dataclass
class Config:
    first_model: str
    second_model: str
    first_price_in: float
    first_price_out: float
    second_price_in: float
    second_price_out: float
    cache_seconds: float
    log_file: str
    hedge_delay_seconds: float = 2.0

    @classmethod
    def from_env(cls, hedge_delay_seconds: float = 2.0) -> "Config":
        return cls(
            first_model=os.environ.get("FIRST_MODEL", ""),
            second_model=os.environ.get("SECOND_MODEL", ""),
            first_price_in=float(os.environ.get("FIRST_PRICE_IN", "0") or "0"),
            first_price_out=float(os.environ.get("FIRST_PRICE_OUT", "0") or "0"),
            second_price_in=float(os.environ.get("SECOND_PRICE_IN", "0") or "0"),
            second_price_out=float(os.environ.get("SECOND_PRICE_OUT", "0") or "0"),
            cache_seconds=float(os.environ.get("CACHE_SECONDS", "3600") or "3600"),
            log_file=os.environ.get("LOG_FILE", "requests.jsonl") or "requests.jsonl",
            hedge_delay_seconds=hedge_delay_seconds,
        )


class AskRequest(BaseModel):
    question: str
    stream: bool = False


def _token_count(usage: Any, attr: str) -> int:
    if usage is None:
        return 0
    val = getattr(usage, attr, None)
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return int(val)
    return 0


def _consume_task_exception(task: asyncio.Task[Any]) -> None:
    if not task.cancelled():
        task.exception()


class AnswerService:
    def __init__(self, config: Config, client: Any | None = None) -> None:
        self.config = config
        self._client = client
        self._cache: dict[str, tuple[str, float]] = {}
        self._total_cost_usd: float = 0.0
        self._lock = threading.Lock()

    def get_client(self) -> Any:
        if self._client is None:
            self._client = genai.Client()
        return self._client

    def _prices_for_model(self, model: str) -> tuple[float, float]:
        if model == self.config.first_model:
            return self.config.first_price_in, self.config.first_price_out
        if model == self.config.second_model:
            return self.config.second_price_in, self.config.second_price_out
        return 0.0, 0.0

    def _compute_cost(self, model: str, usage: Any) -> tuple[float, int, int]:
        in_tokens = _token_count(usage, "prompt_token_count")
        out_tokens = _token_count(usage, "candidates_token_count")
        price_in, price_out = self._prices_for_model(model)
        cost = (in_tokens * price_in + out_tokens * price_out) / 1_000_000.0
        return cost, in_tokens, out_tokens

    def _get_cached(self, question: str) -> str | None:
        if self.config.cache_seconds <= 0:
            return None
        with self._lock:
            entry = self._cache.get(question)
            if entry is None:
                return None
            answer, expires_at = entry
            if time.monotonic() < expires_at:
                return answer
            del self._cache[question]
            return None

    def _set_cached(self, question: str, answer: str) -> None:
        if self.config.cache_seconds <= 0:
            return
        with self._lock:
            self._cache[question] = (
                answer,
                time.monotonic() + self.config.cache_seconds,
            )

    def _record_request(
        self,
        *,
        question: str,
        model: str | None,
        cost_usd: float,
        cached: bool,
        stream: bool,
        input_tokens: int = 0,
        output_tokens: int = 0,
    ) -> None:
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "question": question,
            "model": model,
            "cached": cached,
            "stream": stream,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cost_usd": cost_usd,
        }
        line = json.dumps(record) + "\n"
        log_dir = os.path.dirname(self.config.log_file)
        with self._lock:
            self._total_cost_usd += cost_usd
            if log_dir:
                os.makedirs(log_dir, exist_ok=True)
            with open(self.config.log_file, "a", encoding="utf-8") as f:
                f.write(line)
                f.flush()

    def get_total_cost(self) -> float:
        with self._lock:
            return self._total_cost_usd

    async def _generate_hedged(self, question: str) -> tuple[str, Any]:
        client = self.get_client()
        first_model = self.config.first_model
        second_model = self.config.second_model

        async def call_model(model: str) -> tuple[str, Any]:
            resp = await asyncio.to_thread(
                client.models.generate_content,
                model=model,
                contents=question,
            )
            return model, resp

        first_task = asyncio.create_task(call_model(first_model))
        try:
            done, _ = await asyncio.wait(
                {first_task},
                timeout=self.config.hedge_delay_seconds,
            )
            if done:
                exc = first_task.exception()
                if exc is None:
                    return first_task.result()
                if not second_model:
                    raise exc
                return await call_model(second_model)

            # Nothing came back within hedge_delay_seconds: launch second while first keeps running.
            if not second_model:
                return await first_task

            second_task = asyncio.create_task(call_model(second_model))
            pending: set[asyncio.Task[tuple[str, Any]]] = {first_task, second_task}
            last_exc: BaseException | None = None

            while pending:
                finished, pending = await asyncio.wait(
                    pending,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for task in finished:
                    exc = task.exception()
                    if exc is None:
                        for remaining in pending:
                            remaining.add_done_callback(_consume_task_exception)
                        return task.result()
                    last_exc = exc

            assert last_exc is not None
            raise last_exc
        except BaseException:
            first_task.add_done_callback(_consume_task_exception)
            raise

    async def ask(self, question: str) -> str:
        cached = self._get_cached(question)
        if cached is not None:
            self._record_request(
                question=question,
                model=None,
                cost_usd=0.0,
                cached=True,
                stream=False,
            )
            return cached

        try:
            model, response = await self._generate_hedged(question)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Model call failed: {exc}") from exc

        answer = getattr(response, "text", None) or ""
        usage = getattr(response, "usage_metadata", None)
        cost_usd, in_tokens, out_tokens = self._compute_cost(model, usage)

        self._set_cached(question, answer)
        self._record_request(
            question=question,
            model=model,
            cost_usd=cost_usd,
            cached=False,
            stream=False,
            input_tokens=in_tokens,
            output_tokens=out_tokens,
        )
        return answer

    def _start_stream_producer(
        self,
        model: str,
        question: str,
        loop: asyncio.AbstractEventLoop,
    ) -> asyncio.Queue[tuple[str, Any]]:
        queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
        client = self.get_client()

        def safe_put(item: tuple[str, Any]) -> None:
            if loop.is_closed():
                return
            try:
                loop.call_soon_threadsafe(queue.put_nowait, item)
            except RuntimeError:
                pass

        def worker() -> None:
            try:
                stream = client.models.generate_content_stream(
                    model=model,
                    contents=question,
                )
                for chunk in stream:
                    safe_put(("chunk", chunk))
                safe_put(("done", None))
            except Exception as exc:
                safe_put(("error", exc))

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        return queue

    async def ask_stream(self, question: str) -> AsyncIterator[str]:
        cached = self._get_cached(question)
        if cached is not None:
            self._record_request(
                question=question,
                model=None,
                cost_usd=0.0,
                cached=True,
                stream=True,
            )
            yield f"data: {json.dumps({'text': cached})}\n\n"
            yield "data: [DONE]\n\n"
            return

        loop = asyncio.get_running_loop()
        first_model = self.config.first_model
        second_model = self.config.second_model

        first_q = self._start_stream_producer(first_model, question, loop)

        winner_model: str
        winner_q: asyncio.Queue[tuple[str, Any]]
        first_event: tuple[str, Any]

        try:
            first_event = await asyncio.wait_for(
                first_q.get(),
                timeout=self.config.hedge_delay_seconds,
            )
            if first_event[0] == "error":
                if not second_model:
                    raise first_event[1]
                winner_model = second_model
                winner_q = self._start_stream_producer(second_model, question, loop)
                first_event = await winner_q.get()
                if first_event[0] == "error":
                    raise first_event[1]
            else:
                winner_model = first_model
                winner_q = first_q
        except asyncio.TimeoutError:
            if not second_model:
                winner_model = first_model
                winner_q = first_q
                first_event = await first_q.get()
                if first_event[0] == "error":
                    raise first_event[1]
            else:
                second_q = self._start_stream_producer(second_model, question, loop)
                t1 = asyncio.create_task(first_q.get())
                t2 = asyncio.create_task(second_q.get())
                task_to_source = {
                    t1: (first_model, first_q),
                    t2: (second_model, second_q),
                }
                pending: set[asyncio.Task[tuple[str, Any]]] = {t1, t2}
                chosen: tuple[str, asyncio.Queue[tuple[str, Any]], tuple[str, Any]] | None = None
                last_exc: BaseException | None = None

                while pending:
                    done, pending = await asyncio.wait(
                        pending,
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    for task in done:
                        ev = task.result()
                        if ev[0] != "error":
                            m, q = task_to_source[task]
                            chosen = (m, q, ev)
                            for rem in pending:
                                rem.cancel()
                            break
                        last_exc = ev[1]
                    if chosen is not None:
                        break

                if chosen is None:
                    assert last_exc is not None
                    raise last_exc
                winner_model, winner_q, first_event = chosen

        parts: list[str] = []
        last_usage: Any = None

        async def iter_events() -> AsyncIterator[tuple[str, Any]]:
            yield first_event
            while first_event[0] != "done":
                ev = await winner_q.get()
                yield ev
                if ev[0] in ("done", "error"):
                    break

        async for kind, payload in iter_events():
            if kind == "error":
                raise payload
            if kind == "done":
                break
            if kind == "chunk":
                usage = getattr(payload, "usage_metadata", None)
                if usage is not None:
                    last_usage = usage
                text = getattr(payload, "text", None)
                if text:
                    parts.append(text)
                    yield f"data: {json.dumps({'text': text})}\n\n"

        full_answer = "".join(parts)
        cost_usd, in_tokens, out_tokens = self._compute_cost(winner_model, last_usage)
        self._set_cached(question, full_answer)
        self._record_request(
            question=question,
            model=winner_model,
            cost_usd=cost_usd,
            cached=False,
            stream=True,
            input_tokens=in_tokens,
            output_tokens=out_tokens,
        )
        yield "data: [DONE]\n\n"


def create_app(
    config: Config | None = None,
    client: Any | None = None,
) -> FastAPI:
    cfg = config or Config.from_env()
    service = AnswerService(cfg, client=client)

    application = FastAPI()
    application.state.service = service

    @application.post("/ask")
    async def ask_endpoint(req: AskRequest) -> Any:
        if req.stream:
            return StreamingResponse(
                service.ask_stream(req.question),
                media_type="text/event-stream",
            )
        answer = await service.ask(req.question)
        return {"answer": answer}

    @application.get("/stats")
    async def stats_endpoint() -> dict[str, float]:
        return {"total_cost_usd": service.get_total_cost()}

    return application


app = create_app()
