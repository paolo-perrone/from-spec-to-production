from __future__ import annotations

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from google.genai import types

from app import ServiceConfig, create_app


def make_response(
    text: str | None,
    *,
    in_tokens: int = 100,
    out_tokens: int = 50,
    finish_reason: types.FinishReason | None = types.FinishReason.STOP,
    block_reason: types.BlockedReason | None = None,
) -> types.GenerateContentResponse:
    candidates = []
    if text is not None or finish_reason is not None:
        parts = [types.Part(text=text)] if text is not None else []
        candidates.append(
            types.Candidate(
                content=types.Content(parts=parts, role="model") if parts else None,
                finish_reason=finish_reason,
            )
        )
    prompt_feedback = (
        types.GenerateContentResponsePromptFeedback(block_reason=block_reason)
        if block_reason is not None
        else None
    )
    usage = types.GenerateContentResponseUsageMetadata(
        prompt_token_count=in_tokens,
        candidates_token_count=out_tokens,
        total_token_count=in_tokens + out_tokens,
    )
    return types.GenerateContentResponse(
        candidates=candidates,
        prompt_feedback=prompt_feedback,
        usage_metadata=usage,
    )


class FakeClock:
    def __init__(self, initial: float = 1000.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeModels:
    def __init__(self, non_stream_fn=None, stream_fn=None) -> None:
        self._non_stream_fn = non_stream_fn
        self._stream_fn = stream_fn
        self.calls: list[tuple[str, str, str]] = []

    async def generate_content(self, *, model: str, contents: str, **kwargs: Any):
        self.calls.append(("non_stream", model, contents))
        return await self._non_stream_fn(model, contents)

    async def generate_content_stream(self, *, model: str, contents: str, **kwargs: Any):
        self.calls.append(("stream", model, contents))
        return self._stream_fn(model, contents)


class FakeClient:
    def __init__(self, non_stream_fn=None, stream_fn=None) -> None:
        self.aio = SimpleNamespace(models=FakeModels(non_stream_fn, stream_fn))


def make_config(tmp_path: Path, **overrides: Any) -> ServiceConfig:
    defaults = dict(
        first_model="model-a",
        second_model="model-b",
        first_price_in=1.0,    # $1 / 1M in tokens
        first_price_out=2.0,   # $2 / 1M out tokens
        second_price_in=10.0,  # $10 / 1M in tokens
        second_price_out=20.0, # $20 / 1M out tokens
        cache_seconds=3600.0,
        log_file=str(tmp_path / "requests.jsonl"),
        hedge_delay=0.05,
    )
    defaults.update(overrides)
    return ServiceConfig(**defaults)


def read_log_lines(log_file: str) -> list[dict[str, Any]]:
    path = Path(log_file)
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def parse_sse_events(body: str) -> list[str]:
    events = []
    for block in body.strip().split("\n\n"):
        if block.startswith("data: "):
            events.append(block[len("data: "):])
    return events


def test_env_config_defaults(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("CACHE_SECONDS", raising=False)
    monkeypatch.setenv("FIRST_MODEL", "m1")
    monkeypatch.setenv("SECOND_MODEL", "m2")
    monkeypatch.setenv("FIRST_PRICE_IN", "0.5")
    monkeypatch.setenv("FIRST_PRICE_OUT", "1.5")
    monkeypatch.setenv("SECOND_PRICE_IN", "2.5")
    monkeypatch.setenv("SECOND_PRICE_OUT", "5.0")
    monkeypatch.setenv("LOG_FILE", str(tmp_path / "env.jsonl"))

    cfg = ServiceConfig.from_env()
    assert cfg.first_model == "m1"
    assert cfg.second_model == "m2"
    assert cfg.first_price_in == 0.5
    assert cfg.first_price_out == 1.5
    assert cfg.second_price_in == 2.5
    assert cfg.second_price_out == 5.0
    assert cfg.cache_seconds == 3600.0
    assert cfg.log_file == str(tmp_path / "env.jsonl")


def test_basic_ask_and_stats_and_log(tmp_path: Path) -> None:
    async def non_stream(model: str, question: str):
        return make_response("42", in_tokens=1000, out_tokens=500)

    cfg = make_config(tmp_path)
    fake_client = FakeClient(non_stream_fn=non_stream)
    app = create_app(config=cfg, client=fake_client)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "Meaning of life?"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "42"}

        # Expected cost: (1000 * 1.0 + 500 * 2.0) / 1_000_000 = 0.002
        stats = client.get("/stats")
        assert stats.status_code == 200
        assert stats.json()["total_cost_usd"] == pytest.approx(0.002)

    lines = read_log_lines(cfg.log_file)
    assert len(lines) == 1
    assert lines[0]["cost_usd"] == pytest.approx(0.002)
    assert lines[0]["model"] == "model-a"
    assert len(fake_client.aio.models.calls) == 1


def test_streaming_sse_format_and_cost(tmp_path: Path) -> None:
    async def stream_fn(model: str, question: str):
        yield make_response("Hello ", in_tokens=1000, out_tokens=100, finish_reason=None)
        yield make_response("world!", in_tokens=1000, out_tokens=500, finish_reason=types.FinishReason.STOP)

    cfg = make_config(tmp_path)
    fake_client = FakeClient(stream_fn=stream_fn)
    app = create_app(config=cfg, client=fake_client)

    with TestClient(app) as client:
        with client.stream("POST", "/ask", json={"question": "hi", "stream": True}) as resp:
            assert resp.status_code == 200
            body = resp.read().decode("utf-8")

        events = parse_sse_events(body)
        assert events == ['{"text": "Hello "}', '{"text": "world!"}', "[DONE]"]

        # Cost from final cumulative usage_metadata: (1000*1 + 500*2)/1e6 = 0.002
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.002)

        # Second request should hit cache and stream cached text without calling Gemini
        with client.stream("POST", "/ask", json={"question": "hi", "stream": True}) as resp2:
            body2 = resp2.read().decode("utf-8")
        events2 = parse_sse_events(body2)
        assert events2 == ['{"text": "Hello world!"}', "[DONE]"]
        assert len(fake_client.aio.models.calls) == 1

    lines = read_log_lines(cfg.log_file)
    assert len(lines) == 2
    assert lines[0]["cost_usd"] == pytest.approx(0.002)
    assert lines[1]["cost_usd"] == 0.0
    assert lines[1]["cached"] is True


def test_second_model_fallback_and_cached_while_first_still_down(tmp_path: Path) -> None:
    async def non_stream(model: str, question: str):
        if model == "model-a":
            raise RuntimeError("model-a is down")
        return make_response("backup answer", in_tokens=1000, out_tokens=500)

    cfg = make_config(tmp_path)
    fake_client = FakeClient(non_stream_fn=non_stream)
    app = create_app(config=cfg, client=fake_client)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "q1"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "backup answer"}

        # Asking again must use cached answer and NOT pay again even while model-a is down
        r2 = client.post("/ask", json={"question": "q1"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "backup answer"}

        # model-b cost: (1000*10 + 500*20)/1e6 = 0.02
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.02)
        assert len(fake_client.aio.models.calls) == 2  # only 1st request called a then b

    lines = read_log_lines(cfg.log_file)
    assert len(lines) == 2
    assert lines[0]["cost_usd"] == pytest.approx(0.02)
    assert lines[1]["cost_usd"] == 0.0


def test_hedging_slow_first_model_both_costs_recorded(tmp_path: Path) -> None:
    async def non_stream(model: str, question: str):
        if model == "model-a":
            await asyncio.sleep(0.15)
            return make_response("slow-a", in_tokens=1000, out_tokens=500)  # cost 0.002
        await asyncio.sleep(0.01)
        return make_response("fast-b", in_tokens=1000, out_tokens=500)  # cost 0.02

    cfg = make_config(tmp_path, hedge_delay=0.03)
    fake_client = FakeClient(non_stream_fn=non_stream)
    app = create_app(config=cfg, client=fake_client)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "slow question"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "fast-b"}

    # After TestClient exits (lifespan shutdown awaits background tasks), both calls are accounted for
    lines = read_log_lines(cfg.log_file)
    assert len(lines) == 1
    assert lines[0]["model"] == "model-b"
    assert lines[0]["cost_usd"] == pytest.approx(0.022)
    assert len(lines[0]["calls"]) == 2
    assert app.state.service.total_cost_usd == pytest.approx(0.022)


def test_hedging_streaming_slow_first_model(tmp_path: Path) -> None:
    async def stream_fn(model: str, question: str):
        if model == "model-a":
            await asyncio.sleep(0.15)
            yield make_response("slow-a", in_tokens=1000, out_tokens=500)  # cost 0.002
        else:
            await asyncio.sleep(0.01)
            yield make_response("fast-", in_tokens=1000, out_tokens=200, finish_reason=None)
            yield make_response("b", in_tokens=1000, out_tokens=500)  # cost 0.02

    cfg = make_config(tmp_path, hedge_delay=0.03)
    fake_client = FakeClient(stream_fn=stream_fn)
    app = create_app(config=cfg, client=fake_client)

    with TestClient(app) as client:
        with client.stream("POST", "/ask", json={"question": "slow stream", "stream": True}) as resp:
            assert resp.status_code == 200
            body = resp.read().decode("utf-8")

        events = parse_sse_events(body)
        assert events == ['{"text": "fast-"}', '{"text": "b"}', "[DONE]"]

    lines = read_log_lines(cfg.log_file)
    assert len(lines) == 1
    assert lines[0]["cost_usd"] == pytest.approx(0.022)
    assert app.state.service.total_cost_usd == pytest.approx(0.022)


def test_never_cache_cutoff_answer_non_stream_and_stream(tmp_path: Path) -> None:
    counter = {"n": 0}

    async def non_stream(model: str, question: str):
        counter["n"] += 1
        if counter["n"] == 1:
            return make_response(
                "partial...",
                in_tokens=1000,
                out_tokens=500,
                finish_reason=types.FinishReason.MAX_TOKENS,
            )
        return make_response(
            "complete!",
            in_tokens=1000,
            out_tokens=500,
            finish_reason=types.FinishReason.STOP,
        )

    async def stream_fn(model: str, question: str):
        counter["n"] += 1
        if counter["n"] == 3:
            yield make_response("cut", in_tokens=1000, out_tokens=500, finish_reason=types.FinishReason.MAX_TOKENS)
        else:
            yield make_response("full", in_tokens=1000, out_tokens=500, finish_reason=types.FinishReason.STOP)

    cfg = make_config(tmp_path)
    fake_client = FakeClient(non_stream_fn=non_stream, stream_fn=stream_fn)
    app = create_app(config=cfg, client=fake_client)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "q-cutoff"})
        assert r1.json() == {"answer": "partial..."}

        # Not cached because MAX_TOKENS -> next caller gets a fresh answer
        r2 = client.post("/ask", json={"question": "q-cutoff"})
        assert r2.json() == {"answer": "complete!"}

        # Now it IS cached
        r3 = client.post("/ask", json={"question": "q-cutoff"})
        assert r3.json() == {"answer": "complete!"}
        assert counter["n"] == 2

        # Streaming cutoff: should also NOT cache
        with client.stream("POST", "/ask", json={"question": "q-stream-cut", "stream": True}) as s1:
            assert parse_sse_events(s1.read().decode("utf-8")) == ['{"text": "cut"}', "[DONE]"]
        with client.stream("POST", "/ask", json={"question": "q-stream-cut", "stream": True}) as s2:
            assert parse_sse_events(s2.read().decode("utf-8")) == ['{"text": "full"}', "[DONE]"]
        assert counter["n"] == 4


def test_concurrent_requests_on_just_expired_cache(tmp_path: Path) -> None:
    clock = FakeClock(1000.0)
    call_count = {"n": 0}

    async def non_stream(model: str, question: str):
        call_count["n"] += 1
        await asyncio.sleep(0.02)
        return make_response(f"answer-{call_count['n']}", in_tokens=100, out_tokens=50)

    cfg = make_config(tmp_path, cache_seconds=10.0)
    fake_client = FakeClient(non_stream_fn=non_stream)
    app = create_app(config=cfg, client=fake_client, clock=clock)

    with TestClient(app) as client:
        r0 = client.post("/ask", json={"question": "expiring"})
        assert r0.status_code == 200
        assert r0.json() == {"answer": "answer-1"}

        # Advance clock right past expiration
        clock.advance(10.0)

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(client.post, "/ask", json={"question": "expiring"})
            f2 = pool.submit(client.post, "/ask", json={"question": "expiring"})
            res1, res2 = f1.result(), f2.result()

        assert res1.status_code == 200
        assert res2.status_code == 200
        assert res1.json()["answer"].startswith("answer-")
        assert res2.json()["answer"].startswith("answer-")


def test_caller_disconnects_before_first_words_still_logs_and_costs(tmp_path: Path) -> None:
    async def stream_fn(model: str, question: str):
        await asyncio.sleep(0.05)
        yield make_response("too late", in_tokens=1000, out_tokens=500, finish_reason=types.FinishReason.STOP)

    cfg = make_config(tmp_path, hedge_delay=1.0)
    fake_client = FakeClient(stream_fn=stream_fn)
    app = create_app(config=cfg, client=fake_client)

    async def run_disconnect() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            task = asyncio.create_task(
                ac.post("/ask", json={"question": "disconnect", "stream": True})
            )
            await asyncio.sleep(0.01)
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, httpx.ReadError):
                pass
        await app.state.service.shutdown()

    asyncio.run(run_disconnect())

    assert app.state.service.total_cost_usd == pytest.approx(0.002)
    lines = read_log_lines(cfg.log_file)
    assert len(lines) == 1
    assert lines[0]["cost_usd"] == pytest.approx(0.002)


def test_one_answers_other_blocks_prompt_cost_still_counted(tmp_path: Path) -> None:
    async def non_stream(model: str, question: str):
        if model == "model-a":
            await asyncio.sleep(0.08)
            return make_response("good answer", in_tokens=1000, out_tokens=500)  # cost 0.002
        # model-b blocks prompt but still has prompt_token_count usage
        return make_response(
            None,
            in_tokens=1000,
            out_tokens=0,
            finish_reason=None,
            block_reason=types.BlockedReason.SAFETY,
        )  # cost 0.01

    cfg = make_config(tmp_path, hedge_delay=0.02)
    fake_client = FakeClient(non_stream_fn=non_stream)
    app = create_app(config=cfg, client=fake_client)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "edge"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "good answer"}

    # Total includes both the answering model (0.002) and the blocked model's prompt cost (0.01)
    assert app.state.service.total_cost_usd == pytest.approx(0.012)
    lines = read_log_lines(cfg.log_file)
    assert len(lines) == 1
    assert lines[0]["cost_usd"] == pytest.approx(0.012)
