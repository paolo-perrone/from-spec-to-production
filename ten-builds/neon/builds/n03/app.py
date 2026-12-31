from __future__ import annotations

import asyncio
import json
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from google import genai
from pydantic import BaseModel


@dataclass(frozen=True)
class ModelConfig:
    name: str
    price_in: float
    price_out: float


@dataclass(frozen=True)
class Settings:
    first_model: ModelConfig
    second_model: ModelConfig
    cache_seconds: float = 3600.0
    log_file: Optional[str] = None
    hedge_delay_seconds: float = 2.0

    @classmethod
    def from_env(cls) -> "Settings":
        def _env_float(name: str, default: float) -> float:
            raw = os.environ.get(name)
            if raw is None or raw.strip() == "":
                return default
            return float(raw)

        log_file = os.environ.get("LOG_FILE")
        if log_file is not None and log_file.strip() == "":
            log_file = None

        return cls(
            first_model=ModelConfig(
                name=os.environ.get("FIRST_MODEL", "").strip(),
                price_in=_env_float("FIRST_PRICE_IN", 0.0),
                price_out=_env_float("FIRST_PRICE_OUT", 0.0),
            ),
            second_model=ModelConfig(
                name=os.environ.get("SECOND_MODEL", "").strip(),
                price_in=_env_float("SECOND_PRICE_IN", 0.0),
                price_out=_env_float("SECOND_PRICE_OUT", 0.0),
            ),
            cache_seconds=_env_float("CACHE_SECONDS", 3600.0),
            log_file=log_file,
            hedge_delay_seconds=2.0,
        )


class TTLCache:
    def __init__(
        self,
        ttl_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl = ttl_seconds
        self._clock = clock
        self._store: dict[str, tuple[str, float]] = {}

    def get(self, key: str) -> Optional[str]:
        if self._ttl <= 0:
            return None
        entry = self._store.get(key)
        if entry is None:
            return None
        value, expires_at = entry
        if self._clock() >= expires_at:
            self._store.pop(key, None)
            return None
        return value

    def set(self, key: str, value: str) -> None:
        if self._ttl <= 0:
            return
        now = self._clock()
        self._store[key] = (value, now + self._ttl)


@dataclass
class TokenUsage:
    input_tokens: int = 0
    output_tokens: int = 0

    def update_from_metadata(self, usage_metadata: Any) -> None:
        if usage_metadata is None:
            return
        prompt_tokens = getattr(usage_metadata, "prompt_token_count", None)
        candidates_tokens = getattr(usage_metadata, "candidates_token_count", None)
        thoughts_tokens = getattr(usage_metadata, "thoughts_token_count", None)

        if prompt_tokens is not None:
            self.input_tokens = int(prompt_tokens)
        if candidates_tokens is not None or thoughts_tokens is not None:
            self.output_tokens = int(candidates_tokens or 0) + int(thoughts_tokens or 0)

    def cost_usd(self, model: ModelConfig) -> float:
        return (
            self.input_tokens * model.price_in + self.output_tokens * model.price_out
        ) / 1_000_000.0


class CostTracker:
    def __init__(self, log_file: Optional[str]) -> None:
        self._log_file = log_file
        self.total_cost_usd: float = 0.0

    def record(
        self,
        *,
        cost_usd: float,
        model: Optional[str],
        cached: bool,
        stream: bool,
        input_tokens: int = 0,
        output_tokens: int = 0,
        status: str = "ok",
    ) -> None:
        self.total_cost_usd += cost_usd
        if not self._log_file:
            return
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "model": model,
            "cached": cached,
            "stream": stream,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cost_usd": cost_usd,
            "status": status,
        }
        path = Path(self._log_file)
        if path.parent and str(path.parent) != ".":
            path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
            fh.flush()


class AskRequest(BaseModel):
    question: str
    stream: bool = False


class AskResponse(BaseModel):
    answer: str


class StatsResponse(BaseModel):
    total_cost_usd: float


@dataclass
class _OpenedStream:
    model: ModelConfig
    first_chunks: list[Any]
    stream: AsyncIterator[Any]
    exhausted: bool


async def _cancel_task(task: asyncio.Task[Any]) -> None:
    if task.done():
        # Retrieve exception if any to prevent "Task exception was never retrieved".
        if not task.cancelled():
            task.exception()
        return
    task.cancel()
    try:
        await task
    except (asyncio.CancelledError, Exception):
        pass


async def _close_stream(stream: Any) -> None:
    aclose = getattr(stream, "aclose", None)
    if aclose is not None:
        try:
            await aclose()
        except Exception:
            pass


async def _hedge_call(
    first_fn: Callable[[], Any],
    second_fn: Optional[Callable[[], Any]],
    hedge_delay: float,
    on_discard: Optional[Callable[[Any], Any]] = None,
) -> Any:
    """Run first_fn; if it fails or takes longer than hedge_delay, also run second_fn
    while keeping first_fn running, and return whichever succeeds first."""
    t1: asyncio.Task[Any] = asyncio.create_task(first_fn())

    if second_fn is None:
        return await t1

    done, _ = await asyncio.wait({t1}, timeout=hedge_delay)
    if t1 in done:
        if t1.cancelled():
            raise asyncio.CancelledError()
        exc = t1.exception()
        if exc is None:
            return t1.result()
        # First model failed immediately -> fall back to second model.
        return await second_fn()

    # Timeout elapsed with no response from first model -> keep t1 running and launch t2.
    t2: asyncio.Task[Any] = asyncio.create_task(second_fn())
    pending: set[asyncio.Task[Any]] = {t1, t2}
    last_exc: Optional[BaseException] = None

    try:
        while pending:
            done, pending = await asyncio.wait(
                pending, return_when=asyncio.FIRST_COMPLETED
            )
            winner_result: Any = None
            has_winner = False

            for task in done:
                if task.cancelled():
                    continue
                exc = task.exception()
                if exc is None:
                    if not has_winner:
                        winner_result = task.result()
                        has_winner = True
                    elif on_discard is not None:
                        await on_discard(task.result())
                else:
                    last_exc = exc

            if has_winner:
                for loser in pending:
                    await _cancel_task(loser)
                return winner_result

        assert last_exc is not None
        raise last_exc
    except BaseException:
        for task in pending:
            await _cancel_task(task)
        raise


def create_app(
    settings: Optional[Settings] = None,
    client: Any = None,
    clock: Callable[[], float] = time.monotonic,
) -> FastAPI:
    cfg = settings or Settings.from_env()
    cache = TTLCache(ttl_seconds=cfg.cache_seconds, clock=clock)
    tracker = CostTracker(log_file=cfg.log_file)
    app = FastAPI(title="Answer Service")

    client_holder: dict[str, Any] = {"client": client}

    def get_client() -> Any:
        if client_holder["client"] is None:
            client_holder["client"] = genai.Client()
        return client_holder["client"]

    async def call_generate(model_cfg: ModelConfig, question: str) -> tuple[ModelConfig, Any]:
        c = get_client()
        resp = await c.aio.models.generate_content(
            model=model_cfg.name,
            contents=question,
        )
        return model_cfg, resp

    async def open_stream(model_cfg: ModelConfig, question: str) -> _OpenedStream:
        c = get_client()
        stream = await c.aio.models.generate_content_stream(
            model=model_cfg.name,
            contents=question,
        )
        first_chunks: list[Any] = []
        exhausted = False
        try:
            while True:
                try:
                    chunk = await anext(stream)
                except StopAsyncIteration:
                    exhausted = True
                    break
                first_chunks.append(chunk)
                if getattr(chunk, "text", None):
                    break
        except BaseException:
            await _close_stream(stream)
            raise
        return _OpenedStream(
            model=model_cfg,
            first_chunks=first_chunks,
            stream=stream,
            exhausted=exhausted,
        )

    async def discard_opened_stream(opened: _OpenedStream) -> None:
        await _close_stream(opened.stream)

    @app.post("/ask", response_model=None)
    async def ask(req: AskRequest) -> Any:
        cached_answer = cache.get(req.question)
        if cached_answer is not None:
            tracker.record(
                cost_usd=0.0,
                model=None,
                cached=True,
                stream=req.stream,
                input_tokens=0,
                output_tokens=0,
                status="ok",
            )
            if req.stream:
                async def cached_sse() -> AsyncIterator[str]:
                    if cached_answer:
                        yield f"data: {json.dumps({'text': cached_answer})}\n\n"
                    yield "data: [DONE]\n\n"

                return StreamingResponse(
                    cached_sse(),
                    media_type="text/event-stream",
                    headers={"Cache-Control": "no-cache"},
                )
            return AskResponse(answer=cached_answer)

        if not cfg.first_model.name:
            tracker.record(
                cost_usd=0.0,
                model=None,
                cached=False,
                stream=req.stream,
                status="error",
            )
            raise HTTPException(status_code=500, detail="FIRST_MODEL is not configured")

        has_second = bool(cfg.second_model.name)

        if not req.stream:
            try:
                winner_model, response = await _hedge_call(
                    first_fn=lambda: call_generate(cfg.first_model, req.question),
                    second_fn=(
                        (lambda: call_generate(cfg.second_model, req.question))
                        if has_second
                        else None
                    ),
                    hedge_delay=cfg.hedge_delay_seconds,
                )
            except Exception as exc:
                tracker.record(
                    cost_usd=0.0,
                    model=None,
                    cached=False,
                    stream=False,
                    status="error",
                )
                raise HTTPException(
                    status_code=502, detail=f"Upstream model error: {exc}"
                ) from exc

            answer = getattr(response, "text", None) or ""
            usage = TokenUsage()
            usage.update_from_metadata(getattr(response, "usage_metadata", None))
            cost_usd = usage.cost_usd(winner_model)

            cache.set(req.question, answer)
            tracker.record(
                cost_usd=cost_usd,
                model=winner_model.name,
                cached=False,
                stream=False,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                status="ok",
            )
            return AskResponse(answer=answer)

        # Streaming path
        try:
            opened: _OpenedStream = await _hedge_call(
                first_fn=lambda: open_stream(cfg.first_model, req.question),
                second_fn=(
                    (lambda: open_stream(cfg.second_model, req.question))
                    if has_second
                    else None
                ),
                hedge_delay=cfg.hedge_delay_seconds,
                on_discard=discard_opened_stream,
            )
        except Exception as exc:
            tracker.record(
                cost_usd=0.0,
                model=None,
                cached=False,
                stream=True,
                status="error",
            )
            raise HTTPException(
                status_code=502, detail=f"Upstream model error: {exc}"
            ) from exc

        async def sse_generator() -> AsyncIterator[str]:
            parts: list[str] = []
            usage = TokenUsage()
            status = "ok"
            try:
                for chunk in opened.first_chunks:
                    usage.update_from_metadata(getattr(chunk, "usage_metadata", None))
                    text = getattr(chunk, "text", None)
                    if text:
                        parts.append(text)
                        yield f"data: {json.dumps({'text': text})}\n\n"

                if not opened.exhausted:
                    async for chunk in opened.stream:
                        usage.update_from_metadata(
                            getattr(chunk, "usage_metadata", None)
                        )
                        text = getattr(chunk, "text", None)
                        if text:
                            parts.append(text)
                            yield f"data: {json.dumps({'text': text})}\n\n"

                full_answer = "".join(parts)
                cache.set(req.question, full_answer)
                yield "data: [DONE]\n\n"
            except Exception:
                status = "error"
                raise
            finally:
                await _close_stream(opened.stream)
                cost_usd = usage.cost_usd(opened.model)
                tracker.record(
                    cost_usd=cost_usd,
                    model=opened.model.name,
                    cached=False,
                    stream=True,
                    input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens,
                    status=status,
                )

        return StreamingResponse(
            sse_generator(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/stats", response_model=StatsResponse)
    async def stats() -> StatsResponse:
        return StatsResponse(total_cost_usd=tracker.total_cost_usd)

    return app


app = create_app()
