from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from google.genai import types

import main


@dataclass
class FakeUsage:
    prompt_token_count: int | None = 0
    candidates_token_count: int | None = 0


@dataclass
class FakePromptFeedback:
    block_reason: Any = None


@dataclass
class FakeCandidate:
    finish_reason: Any = types.FinishReason.STOP
    content: Any = None


@dataclass
class FakeResponse:
    text: str | None = None
    usage_metadata: FakeUsage | None = None
    candidates: list[FakeCandidate] | None = None
    prompt_feedback: FakePromptFeedback | None = None


class FakeAsyncModels:
    def __init__(self, generate_fn: Any = None, stream_fn: Any = None) -> None:
        self._generate_fn = generate_fn
        self._stream_fn = stream_fn

    async def generate_content(self, *, model: str, contents: Any, config: Any = None) -> Any:
        return await self._generate_fn(model=model, contents=contents, config=config)

    async def generate_content_stream(self, *, model: str, contents: Any, config: Any = None) -> Any:
        return self._stream_fn(model=model, contents=contents, config=config)


class FakeAio:
    def __init__(self, models: FakeAsyncModels) -> None:
        self.models = models


class FakeClient:
    def __init__(self, generate_fn: Any = None, stream_fn: Any = None) -> None:
        self.aio = FakeAio(FakeAsyncModels(generate_fn=generate_fn, stream_fn=stream_fn))


@pytest.fixture
def env_setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    log_file = tmp_path / "requests.jsonl"
    monkeypatch.setenv("FIRST_MODEL", "model-a")
    monkeypatch.setenv("SECOND_MODEL", "model-b")
    monkeypatch.setenv("FIRST_PRICE_IN", "1.0")
    monkeypatch.setenv("FIRST_PRICE_OUT", "2.0")
    monkeypatch.setenv("SECOND_PRICE_IN", "10.0")
    monkeypatch.setenv("SECOND_PRICE_OUT", "20.0")
    monkeypatch.setenv("CACHE_SECONDS", "3600")
    monkeypatch.setenv("LOG_FILE", str(log_file))
    return log_file


def _read_logs(log_file: Path) -> list[dict[str, Any]]:
    if not log_file.exists():
        return []
    return [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_default_cache_seconds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CACHE_SECONDS", raising=False)
    settings = main.get_settings()
    assert settings.cache_seconds == 3600.0


def test_basic_ask_and_stats_and_cache(env_setup: Path) -> None:
    calls: list[str] = []

    async def gen(*, model: str, contents: str, config: Any = None) -> FakeResponse:
        calls.append(model)
        return FakeResponse(
            text="42",
            usage_metadata=FakeUsage(prompt_token_count=1_000_000, candidates_token_count=500_000),
            candidates=[FakeCandidate(finish_reason=types.FinishReason.STOP)],
        )

    app = main.create_app(client=FakeClient(generate_fn=gen))  # type: ignore[arg-type]
    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "What is the answer?"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "42"}

        # Expected cost: 1M * 1.0 + 0.5M * 2.0 = 2.0
        stats1 = client.get("/stats").json()
        assert stats1["total_cost_usd"] == pytest.approx(2.0)

        # Second call hits cache: no new model call, cost stays 2.0
        r2 = client.post("/ask", json={"question": "What is the answer?"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "42"}
        assert calls == ["model-a"]

        stats2 = client.get("/stats").json()
        assert stats2["total_cost_usd"] == pytest.approx(2.0)

    logs = _read_logs(env_setup)
    assert len(logs) == 2
    assert logs[0]["cost_usd"] == pytest.approx(2.0)
    assert logs[0]["cached"] is False
    assert logs[1]["cost_usd"] == pytest.approx(0.0)
    assert logs[1]["cached"] is True


def test_streaming_sse_and_cache(env_setup: Path) -> None:
    calls: list[str] = []

    async def stream_gen(*, model: str, contents: str, config: Any = None) -> Any:
        calls.append(model)
        yield FakeResponse(text="Hello ")
        yield FakeResponse(
            text="world",
            usage_metadata=FakeUsage(prompt_token_count=500_000, candidates_token_count=250_000),
            candidates=[FakeCandidate(finish_reason=types.FinishReason.STOP)],
        )

    app = main.create_app(client=FakeClient(stream_fn=stream_gen))  # type: ignore[arg-type]
    with TestClient(app) as client:
        with client.stream("POST", "/ask", json={"question": "Greet", "stream": True}) as resp:
            assert resp.status_code == 200
            lines = [line for line in resp.iter_lines() if line]

        assert lines == [
            'data: {"text": "Hello "}',
            'data: {"text": "world"}',
            "data: [DONE]",
        ]

        # Expected cost: 0.5 * 1.0 + 0.25 * 2.0 = 1.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(1.0)

        # Cached on non-streaming too
        r2 = client.post("/ask", json={"question": "Greet"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "Hello world"}
        assert calls == ["model-a"]

    logs = _read_logs(env_setup)
    assert len(logs) == 2
    assert logs[0]["cost_usd"] == pytest.approx(1.0)
    assert logs[1]["cost_usd"] == pytest.approx(0.0)


def test_fallback_on_first_failure_caches_second_model_answer(env_setup: Path) -> None:
    calls: list[str] = []

    async def gen(*, model: str, contents: str, config: Any = None) -> FakeResponse:
        calls.append(model)
        if model == "model-a":
            raise RuntimeError("model-a is down")
        return FakeResponse(
            text="from-b",
            usage_metadata=FakeUsage(prompt_token_count=100_000, candidates_token_count=100_000),
            candidates=[FakeCandidate(finish_reason=types.FinishReason.STOP)],
        )

    app = main.create_app(client=FakeClient(generate_fn=gen), hedge_delay=2.0)  # type: ignore[arg-type]
    with TestClient(app) as client:
        t0 = time.monotonic()
        r1 = client.post("/ask", json={"question": "Q1"})
        elapsed = time.monotonic() - t0
        assert r1.status_code == 200
        assert r1.json() == {"answer": "from-b"}
        assert elapsed < 1.0  # Immediate fallback, did not wait 2s
        assert calls == ["model-a", "model-b"]

        # Cost for model-b: 0.1 * 10 + 0.1 * 20 = 3.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(3.0)

        # Asking again hits cache, even while model-a is still down
        r2 = client.post("/ask", json={"question": "Q1"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "from-b"}
        assert calls == ["model-a", "model-b"]
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(3.0)


def test_hedged_request_counts_both_models_even_unused_one(env_setup: Path) -> None:
    async def gen(*, model: str, contents: str, config: Any = None) -> FakeResponse:
        if model == "model-a":
            await asyncio.sleep(0.25)
            return FakeResponse(
                text="slow-a",
                usage_metadata=FakeUsage(prompt_token_count=1_000_000, candidates_token_count=0),
                candidates=[FakeCandidate(finish_reason=types.FinishReason.STOP)],
            )
        await asyncio.sleep(0.02)
        return FakeResponse(
            text="fast-b",
            usage_metadata=FakeUsage(prompt_token_count=100_000, candidates_token_count=0),
            candidates=[FakeCandidate(finish_reason=types.FinishReason.STOP)],
        )

    app = main.create_app(client=FakeClient(generate_fn=gen), hedge_delay=0.05)  # type: ignore[arg-type]
    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "Hedge me"})
        assert r.status_code == 200
        assert r.json() == {"answer": "fast-b"}

    # After TestClient exits lifespan, background model-a task has completed too.
    # model-b cost: 0.1 * 10 = 1.0; model-a cost: 1.0 * 1.0 = 1.0 -> total 2.0
    assert app.state.service.total_cost_usd == pytest.approx(2.0)


def test_never_cache_cutoff_answer_non_stream_and_stream(env_setup: Path) -> None:
    attempt = 0

    async def gen(*, model: str, contents: str, config: Any = None) -> FakeResponse:
        nonlocal attempt
        attempt += 1
        if attempt == 1:
            return FakeResponse(
                text="partial...",
                usage_metadata=FakeUsage(prompt_token_count=100_000, candidates_token_count=50_000),
                candidates=[FakeCandidate(finish_reason=types.FinishReason.MAX_TOKENS)],
            )
        return FakeResponse(
            text="complete answer",
            usage_metadata=FakeUsage(prompt_token_count=100_000, candidates_token_count=100_000),
            candidates=[FakeCandidate(finish_reason=types.FinishReason.STOP)],
        )

    app = main.create_app(client=FakeClient(generate_fn=gen))  # type: ignore[arg-type]
    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "Cut off test"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "partial..."}

        # Next person gets a new answer, not the cut-off one
        r2 = client.post("/ask", json={"question": "Cut off test"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "complete answer"}
        assert attempt == 2

        # Third person gets the cached complete answer
        r3 = client.post("/ask", json={"question": "Cut off test"})
        assert r3.json() == {"answer": "complete answer"}
        assert attempt == 2

    # Also test streaming cut-off not cached
    stream_attempt = 0

    async def stream_gen(*, model: str, contents: str, config: Any = None) -> Any:
        nonlocal stream_attempt
        stream_attempt += 1
        if stream_attempt == 1:
            yield FakeResponse(
                text="cut",
                usage_metadata=FakeUsage(prompt_token_count=10_000, candidates_token_count=10_000),
                candidates=[FakeCandidate(finish_reason=types.FinishReason.MAX_TOKENS)],
            )
            return
        yield FakeResponse(
            text="full",
            usage_metadata=FakeUsage(prompt_token_count=10_000, candidates_token_count=10_000),
            candidates=[FakeCandidate(finish_reason=types.FinishReason.STOP)],
        )

    app2 = main.create_app(client=FakeClient(stream_fn=stream_gen))  # type: ignore[arg-type]
    with TestClient(app2) as client2:
        with client2.stream("POST", "/ask", json={"question": "Stream cutoff", "stream": True}) as s1:
            lines1 = [l for l in s1.iter_lines() if l]
        assert lines1 == ['data: {"text": "cut"}', "data: [DONE]"]

        r_next = client2.post("/ask", json={"question": "Stream cutoff", "stream": True})
        assert 'data: {"text": "full"}' in r_next.text
        assert stream_attempt == 2


def test_concurrent_requests_on_expired_cache_both_succeed(
    env_setup: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CACHE_SECONDS", "0.05")
    counter = 0

    async def gen(*, model: str, contents: str, config: Any = None) -> FakeResponse:
        nonlocal counter
        counter += 1
        await asyncio.sleep(0.02)
        return FakeResponse(
            text=f"ans-{counter}",
            usage_metadata=FakeUsage(prompt_token_count=10_000, candidates_token_count=10_000),
            candidates=[FakeCandidate(finish_reason=types.FinishReason.STOP)],
        )

    app = main.create_app(client=FakeClient(generate_fn=gen))  # type: ignore[arg-type]

    async def run_concurrent() -> None:
        import httpx

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            r0 = await ac.post("/ask", json={"question": "expire-me"})
            assert r0.status_code == 200
            await asyncio.sleep(0.08)  # Let cache expire
            r1, r2 = await asyncio.gather(
                ac.post("/ask", json={"question": "expire-me"}),
                ac.post("/ask", json={"question": "expire-me"}),
            )
            assert r1.status_code == 200
            assert r2.status_code == 200
            assert r1.json()["answer"].startswith("ans-")
            assert r2.json()["answer"].startswith("ans-")

    asyncio.run(run_concurrent())


def test_one_answers_other_blocks_prompt_still_counts_paid_answer(env_setup: Path) -> None:
    async def gen(*, model: str, contents: str, config: Any = None) -> FakeResponse:
        if model == "model-a":
            await asyncio.sleep(0.08)
            return FakeResponse(
                text="safe-answer",
                usage_metadata=FakeUsage(prompt_token_count=1_000_000, candidates_token_count=500_000),
                candidates=[FakeCandidate(finish_reason=types.FinishReason.STOP)],
            )
        # model-b blocks the prompt with None candidates_token_count
        await asyncio.sleep(0.01)
        return FakeResponse(
            text=None,
            usage_metadata=FakeUsage(prompt_token_count=100_000, candidates_token_count=None),
            candidates=[],
            prompt_feedback=FakePromptFeedback(block_reason=types.BlockedReason.SAFETY),
        )

    app = main.create_app(client=FakeClient(generate_fn=gen), hedge_delay=0.02)  # type: ignore[arg-type]
    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "Edgy prompt"})
        assert r.status_code == 200
        assert r.json() == {"answer": "safe-answer"}
        stats = client.get("/stats").json()
        # model-a: 1.0 + 1.0 = 2.0; model-b: 0.1 * 10 = 1.0 -> total 3.0
        assert stats["total_cost_usd"] == pytest.approx(3.0)


def test_caller_disconnects_before_first_words_still_logs_and_counts_cost(env_setup: Path) -> None:
    async def slow_stream(*, model: str, contents: str, config: Any = None) -> Any:
        await asyncio.sleep(0.15)
        yield FakeResponse(
            text="late words",
            usage_metadata=FakeUsage(prompt_token_count=1_000_000, candidates_token_count=500_000),
            candidates=[FakeCandidate(finish_reason=types.FinishReason.STOP)],
        )

    app = main.create_app(client=FakeClient(stream_fn=slow_stream), hedge_delay=5.0)  # type: ignore[arg-type]

    async def simulate_disconnect() -> None:
        # Start lifespan and simulate an ASGI request that disconnects before first chunk
        sent_events: list[dict[str, Any]] = []
        disconnected = asyncio.Event()

        async def receive() -> dict[str, Any]:
            if not disconnected.is_set():
                return {
                    "type": "http.request",
                    "body": json.dumps({"question": "Disconnect me", "stream": True}).encode(),
                    "more_body": False,
                }
            await asyncio.sleep(10)
            return {"type": "http.disconnect"}

        async def send(message: dict[str, Any]) -> None:
            sent_events.append(message)
            if message["type"] == "http.response.start":
                # Disconnect immediately after headers, before first words!
                disconnected.set()

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/ask",
            "raw_path": b"/ask",
            "query_string": b"",
            "headers": [(b"content-type", b"application/json")],
            "client": ("127.0.0.1", 12345),
            "server": ("127.0.0.1", 8000),
        }

        async def run_asgi() -> None:
            await app(scope, receive, send)

        # Simulate Starlette/uvicorn cancelling the request task on client disconnect
        req_task = asyncio.create_task(run_asgi())
        await disconnected.wait()
        await asyncio.sleep(0.02)
        req_task.cancel()
        try:
            await req_task
        except asyncio.CancelledError:
            pass

        # Wait for background tasks to finish
        if app.state.service.pending_tasks:
            await asyncio.gather(*list(app.state.service.pending_tasks), return_exceptions=True)

    asyncio.run(simulate_disconnect())

    assert app.state.service.total_cost_usd == pytest.approx(2.0)
    logs = _read_logs(env_setup)
    assert len(logs) == 1
    assert logs[0]["question"] == "Disconnect me"
    assert logs[0]["cost_usd"] == pytest.approx(2.0)


def test_streaming_hedged_request_switches_to_faster_second_model(env_setup: Path) -> None:
    async def stream_gen(*, model: str, contents: str, config: Any = None) -> Any:
        if model == "model-a":
            await asyncio.sleep(0.25)
            yield FakeResponse(
                text="slow-a",
                usage_metadata=FakeUsage(prompt_token_count=1_000_000, candidates_token_count=0),
                candidates=[FakeCandidate(finish_reason=types.FinishReason.STOP)],
            )
        else:
            await asyncio.sleep(0.01)
            yield FakeResponse(text="fast-")
            yield FakeResponse(
                text="b",
                usage_metadata=FakeUsage(prompt_token_count=100_000, candidates_token_count=0),
                candidates=[FakeCandidate(finish_reason=types.FinishReason.STOP)],
            )

    app = main.create_app(client=FakeClient(stream_fn=stream_gen), hedge_delay=0.05)  # type: ignore[arg-type]
    with TestClient(app) as client:
        with client.stream("POST", "/ask", json={"question": "Stream hedge", "stream": True}) as resp:
            assert resp.status_code == 200
            lines = [l for l in resp.iter_lines() if l]
        assert lines == [
            'data: {"text": "fast-"}',
            'data: {"text": "b"}',
            "data: [DONE]",
        ]

    # Both model-a (1.0) and model-b (1.0) costs counted
    assert app.state.service.total_cost_usd == pytest.approx(2.0)
