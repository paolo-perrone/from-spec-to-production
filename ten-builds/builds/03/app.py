import asyncio
import inspect
import json
import os
import time
from dataclasses import dataclass
from typing import Any, AsyncIterator

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from google import genai
from pydantic import BaseModel


class AskRequest(BaseModel):
    question: str
    stream: bool = False


class AskResponse(BaseModel):
    answer: str


class StatsResponse(BaseModel):
    total_cost_usd: float


@dataclass(frozen=True)
class ModelSpec:
    name: str
    price_in: float
    price_out: float


@dataclass(frozen=True)
class Settings:
    first_model: ModelSpec
    second_model: ModelSpec
    cache_seconds: float
    log_file: str
    hedge_delay: float = 2.0

    @classmethod
    def from_env(cls, hedge_delay: float = 2.0) -> "Settings":
        return cls(
            first_model=ModelSpec(
                name=os.environ.get("FIRST_MODEL", "gemini-2.5-flash"),
                price_in=float(os.environ.get("FIRST_PRICE_IN", "0")),
                price_out=float(os.environ.get("FIRST_PRICE_OUT", "0")),
            ),
            second_model=ModelSpec(
                name=os.environ.get("SECOND_MODEL", "gemini-2.5-pro"),
                price_in=float(os.environ.get("SECOND_PRICE_IN", "0")),
                price_out=float(os.environ.get("SECOND_PRICE_OUT", "0")),
            ),
            cache_seconds=float(os.environ.get("CACHE_SECONDS", "3600")),
            log_file=os.environ.get("LOG_FILE", "requests.jsonl"),
            hedge_delay=hedge_delay,
        )


def _extract_tokens(response_or_chunk: Any) -> tuple[int, int]:
    usage = getattr(response_or_chunk, "usage_metadata", None)
    if usage is None:
        return 0, 0
    in_tokens = getattr(usage, "prompt_token_count", None) or 0
    out_tokens = getattr(usage, "candidates_token_count", None) or 0
    return int(in_tokens), int(out_tokens)


def _compute_cost_usd(spec: ModelSpec, in_tokens: int, out_tokens: int) -> float:
    return (in_tokens * spec.price_in + out_tokens * spec.price_out) / 1_000_000.0


def _append_log(log_file: str, entry: dict[str, Any]) -> None:
    parent = os.path.dirname(log_file)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(log_file, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
        f.flush()


async def _race_hedge(
    first_coro_factory: Any,
    second_coro_factory: Any,
    first_spec: ModelSpec,
    second_spec: ModelSpec,
    hedge_delay: float,
) -> tuple[ModelSpec, Any]:
    """Run first model; if it fails or takes longer than hedge_delay, also run second.

    Keeps the first running when the delay expires and returns whichever succeeds first.
    """
    t1 = asyncio.create_task(first_coro_factory(first_spec))
    task_to_spec = {t1: first_spec}

    done, pending = await asyncio.wait({t1}, timeout=hedge_delay)
    if t1 in done:
        exc = t1.exception()
        if exc is None:
            return first_spec, t1.result()
        # First model failed within hedge_delay: fall back to second immediately.
        t2 = asyncio.create_task(second_coro_factory(second_spec))
        try:
            result = await t2
        except Exception as second_exc:
            raise second_exc from exc
        return second_spec, result

    # Hedge delay elapsed with no answer yet: start second while keeping first running.
    t2 = asyncio.create_task(second_coro_factory(second_spec))
    task_to_spec[t2] = second_spec
    pending = {t1, t2}
    last_exc: BaseException | None = None

    while pending:
        done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            exc = task.exception()
            if exc is None:
                for p in pending:
                    p.cancel()
                return task_to_spec[task], task.result()
            last_exc = exc

    assert last_exc is not None
    raise last_exc


def create_app(
    client: Any | None = None,
    settings: Settings | None = None,
    hedge_delay: float = 2.0,
) -> FastAPI:
    app = FastAPI(title="Answer Service")
    cfg = settings or Settings.from_env(hedge_delay=hedge_delay)

    app.state.settings = cfg
    app.state.client = client
    app.state.cache: dict[str, tuple[str, float]] = {}
    app.state.total_cost_usd = 0.0

    def get_client() -> Any:
        if app.state.client is None:
            app.state.client = genai.Client()
        return app.state.client

    def get_cached(question: str) -> str | None:
        if cfg.cache_seconds <= 0:
            return None
        entry = app.state.cache.get(question)
        if entry is None:
            return None
        answer, expires_at = entry
        if time.monotonic() >= expires_at:
            del app.state.cache[question]
            return None
        return answer

    def set_cached(question: str, answer: str) -> None:
        if cfg.cache_seconds <= 0:
            return
        app.state.cache[question] = (answer, time.monotonic() + cfg.cache_seconds)

    def record_request(
        *,
        question: str,
        model: str,
        in_tokens: int,
        out_tokens: int,
        cost_usd: float,
        cached: bool,
        stream: bool,
    ) -> None:
        app.state.total_cost_usd += cost_usd
        _append_log(
            cfg.log_file,
            {
                "timestamp": time.time(),
                "question": question,
                "model": model,
                "input_tokens": in_tokens,
                "output_tokens": out_tokens,
                "cost_usd": cost_usd,
                "cached": cached,
                "stream": stream,
            },
        )

    async def call_generate_content(spec: ModelSpec, question: str) -> Any:
        c = get_client()
        return await c.aio.models.generate_content(model=spec.name, contents=question)

    async def open_stream_first_chunk(
        spec: ModelSpec, question: str
    ) -> tuple[str | None, AsyncIterator[Any], int, int]:
        c = get_client()
        stream_or_coro = c.aio.models.generate_content_stream(
            model=spec.name, contents=question
        )
        stream = (
            await stream_or_coro
            if inspect.isawaitable(stream_or_coro)
            else stream_or_coro
        )
        iterator = stream.__aiter__()
        in_tokens, out_tokens = 0, 0
        while True:
            try:
                chunk = await iterator.__anext__()
            except StopAsyncIteration:
                return None, iterator, in_tokens, out_tokens
            c_in, c_out = _extract_tokens(chunk)
            if c_in or c_out:
                in_tokens, out_tokens = c_in, c_out
            text = getattr(chunk, "text", None)
            if text:
                return text, iterator, in_tokens, out_tokens

    @app.post("/ask", response_model=None)
    async def ask(req: AskRequest) -> Any:
        cached_answer = get_cached(req.question)
        if cached_answer is not None:
            record_request(
                question=req.question,
                model="cache",
                in_tokens=0,
                out_tokens=0,
                cost_usd=0.0,
                cached=True,
                stream=req.stream,
            )
            if req.stream:

                async def cached_sse() -> AsyncIterator[str]:
                    yield f"data: {json.dumps({'text': cached_answer})}\n\n"
                    yield "data: [DONE]\n\n"

                return StreamingResponse(cached_sse(), media_type="text/event-stream")
            return AskResponse(answer=cached_answer)

        if not req.stream:
            try:
                winner_spec, response = await _race_hedge(
                    lambda s: call_generate_content(s, req.question),
                    lambda s: call_generate_content(s, req.question),
                    cfg.first_model,
                    cfg.second_model,
                    cfg.hedge_delay,
                )
            except Exception as exc:
                raise HTTPException(
                    status_code=502, detail=f"Both models failed: {exc}"
                ) from exc

            answer = getattr(response, "text", None) or ""
            in_tokens, out_tokens = _extract_tokens(response)
            cost_usd = _compute_cost_usd(winner_spec, in_tokens, out_tokens)
            set_cached(req.question, answer)
            record_request(
                question=req.question,
                model=winner_spec.name,
                in_tokens=in_tokens,
                out_tokens=out_tokens,
                cost_usd=cost_usd,
                cached=False,
                stream=False,
            )
            return AskResponse(answer=answer)

        # Streaming request
        try:
            winner_spec, first_state = await _race_hedge(
                lambda s: open_stream_first_chunk(s, req.question),
                lambda s: open_stream_first_chunk(s, req.question),
                cfg.first_model,
                cfg.second_model,
                cfg.hedge_delay,
            )
        except Exception as exc:
            raise HTTPException(
                status_code=502, detail=f"Both models failed: {exc}"
            ) from exc

        first_text, iterator, init_in, init_out = first_state

        async def event_stream() -> AsyncIterator[str]:
            parts: list[str] = []
            in_tokens, out_tokens = init_in, init_out

            if first_text:
                parts.append(first_text)
                yield f"data: {json.dumps({'text': first_text})}\n\n"

            async for chunk in iterator:
                c_in, c_out = _extract_tokens(chunk)
                if c_in or c_out:
                    in_tokens, out_tokens = c_in, c_out
                text = getattr(chunk, "text", None)
                if text:
                    parts.append(text)
                    yield f"data: {json.dumps({'text': text})}\n\n"

            full_answer = "".join(parts)
            cost_usd = _compute_cost_usd(winner_spec, in_tokens, out_tokens)
            set_cached(req.question, full_answer)
            record_request(
                question=req.question,
                model=winner_spec.name,
                in_tokens=in_tokens,
                out_tokens=out_tokens,
                cost_usd=cost_usd,
                cached=False,
                stream=True,
            )
            yield "data: [DONE]\n\n"

        return StreamingResponse(event_stream(), media_type="text/event-stream")

    @app.get("/stats", response_model=StatsResponse)
    async def stats() -> StatsResponse:
        return StatsResponse(total_cost_usd=app.state.total_cost_usd)

    return app


app = create_app()
