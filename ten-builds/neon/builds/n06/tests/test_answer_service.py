from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any, AsyncIterator, Callable

import httpx
import pytest
from fastapi.testclient import TestClient
from google.genai import types

from app import create_app
from config import Config


# ---------------------------------------------------------------------------
# Helpers to build real google.genai.types.GenerateContentResponse objects
# ---------------------------------------------------------------------------

def make_response(
    text: str | None,
    *,
    finish_reason: str | None = "STOP",
    prompt_tokens: int | None = 100,
    output_tokens: int | None = 50,
    block_reason: str | None = None,
) -> types.GenerateContentResponse:
    payload: dict[str, Any] = {}
    if block_reason is not None:
        payload["promptFeedback"] = {"blockReason": block_reason}
    if text is not None or finish_reason is not None:
        cand: dict[str, Any] = {"index": 0}
        if text is not None:
            cand["content"] = {"parts": [{"text": text}], "role": "model"}
        if finish_reason is not None:
            cand["finishReason"] = finish_reason
        payload["candidates"] = [cand]
    if prompt_tokens is not None or output_tokens is not None:
        usage: dict[str, Any] = {}
        if prompt_tokens is not None:
            usage["promptTokenCount"] = prompt_tokens
        if output_tokens is not None:
            usage["candidatesTokenCount"] = output_tokens
        payload["usageMetadata"] = usage
    return types.GenerateContentResponse.model_validate(payload)


class FakeAsyncModels:
    def __init__(
        self,
        *,
        on_generate: Callable[[str, Any], Any] | None = None,
        on_stream: Callable[[str, Any], AsyncIterator[Any]] | None = None,
    ) -> None:
        self.on_generate = on_generate
        self.on_stream = on_stream
        self.generate_calls: list[tuple[str, Any]] = []
        self.stream_calls: list[tuple[str, Any]] = []

    async def generate_content(self, *, model: str, contents: Any, config: Any = None):
        self.generate_calls.append((model, contents))
        if self.on_generate is None:
            return make_response(f"answer from {model}")
        result = self.on_generate(model, contents)
        if asyncio.iscoroutine(result):
            return await result
        return result

    async def generate_content_stream(self, *, model: str, contents: Any, config: Any = None):
        self.stream_calls.append((model, contents))
        if self.on_stream is None:
            async def _default():
                yield make_response("hello ", finish_reason=None, prompt_tokens=None, output_tokens=None)
                yield make_response("world", finish_reason="STOP", prompt_tokens=100, output_tokens=50)
            return _default()
        result = self.on_stream(model, contents)
        if asyncio.iscoroutine(result):
            return await result
        return result


class FakeGenAIClient:
    def __init__(
        self,
        *,
        on_generate: Callable[[str, Any], Any] | None = None,
        on_stream: Callable[[str, Any], AsyncIterator[Any]] | None = None,
    ) -> None:
        self.models = FakeAsyncModels(on_generate=on_generate, on_stream=on_stream)
        self.aio = self  # client.aio.models


class FakeClock:
    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def make_config(tmp_path: Path, **overrides: Any) -> Config:
    defaults = dict(
        first_model="gemini-fast",
        second_model="gemini-backup",
        first_price_in=1.0,    # $1 / 1M input tokens
        first_price_out=2.0,   # $2 / 1M output tokens
        second_price_in=3.0,   # $3 / 1M input tokens
        second_price_out=6.0,  # $6 / 1M output tokens
        cache_seconds=3600.0,
        log_file=str(tmp_path / "requests.jsonl"),
        hedge_delay_seconds=0.1,  # fast for tests
    )
    defaults.update(overrides)
    return Config(**defaults)


def read_log_lines(log_file: str) -> list[dict[str, Any]]:
    p = Path(log_file)
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def parse_sse_events(raw_text: str) -> list[str]:
    events = []
    for line in raw_text.splitlines():
        if line.startswith("data: "):
            events.append(line[len("data: "):])
    return events


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_config_from_env_defaults(monkeypatch, tmp_path):
    monkeypatch.setenv("FIRST_MODEL", "m1")
    monkeypatch.setenv("SECOND_MODEL", "m2")
    monkeypatch.setenv("FIRST_PRICE_IN", "0.5")
    monkeypatch.setenv("FIRST_PRICE_OUT", "1.5")
    monkeypatch.setenv("SECOND_PRICE_IN", "2.5")
    monkeypatch.setenv("SECOND_PRICE_OUT", "5.0")
    monkeypatch.delenv("CACHE_SECONDS", raising=False)
    monkeypatch.delenv("HEDGE_DELAY_SECONDS", raising=False)
    log_path = str(tmp_path / "env.jsonl")
    monkeypatch.setenv("LOG_FILE", log_path)

    cfg = Config.from_env()
    assert cfg.first_model == "m1"
    assert cfg.second_model == "m2"
    assert cfg.first_price_in == 0.5
    assert cfg.first_price_out == 1.5
    assert cfg.second_price_in == 2.5
    assert cfg.second_price_out == 5.0
    assert cfg.cache_seconds == 3600.0
    assert cfg.hedge_delay_seconds == 2.0
    assert cfg.log_file == log_path


def test_basic_ask_cost_log_and_stats(tmp_path):
    cfg = make_config(tmp_path)
    fake_client = FakeGenAIClient(
        on_generate=lambda m, q: make_response("42", prompt_tokens=1000, output_tokens=500)
    )
    app = create_app(config=cfg, client=fake_client)

    with TestClient(app) as client:
        assert client.get("/stats").json() == {"total_cost_usd": 0.0}

        resp = client.post("/ask", json={"question": "What is the answer?"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "42"}

        # cost = (1000 * 1.0 + 500 * 2.0) / 1_000_000 = 0.002
        expected_cost = (1000 * 1.0 + 500 * 2.0) / 1_000_000.0
        stats = client.get("/stats").json()
        assert stats["total_cost_usd"] == pytest.approx(expected_cost)

    assert len(fake_client.models.generate_calls) == 1
    assert fake_client.models.generate_calls[0][0] == "gemini-fast"

    logs = read_log_lines(cfg.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(expected_cost)


def test_streaming_ask_sse_format_and_cost(tmp_path):
    cfg = make_config(tmp_path)

    async def stream_gen(model: str, question: str):
        yield make_response("Hello ", finish_reason=None, prompt_tokens=None, output_tokens=None)
        yield make_response("world!", finish_reason="STOP", prompt_tokens=2000, output_tokens=1000)

    fake_client = FakeGenAIClient(on_stream=lambda m, q: stream_gen(m, q))
    app = create_app(config=cfg, client=fake_client)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "Greet me", "stream": True})
        assert resp.status_code == 200
        assert "text/event-stream" in resp.headers["content-type"]

        events = parse_sse_events(resp.text)
        assert events == [
            json.dumps({"text": "Hello "}),
            json.dumps({"text": "world!"}),
            "[DONE]",
        ]

        expected_cost = (2000 * 1.0 + 1000 * 2.0) / 1_000_000.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(expected_cost)

        # Second request (non-streaming) hits cache populated by stream!
        resp2 = client.post("/ask", json={"question": "Greet me"})
        assert resp2.status_code == 200
        assert resp2.json() == {"answer": "Hello world!"}
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(expected_cost)

    logs = read_log_lines(cfg.log_file)
    assert len(logs) == 2
    assert logs[0]["cost_usd"] == pytest.approx(expected_cost)
    assert logs[1]["cost_usd"] == pytest.approx(0.0)


def test_cache_hit_and_expiry(tmp_path):
    clock = FakeClock(100.0)
    cfg = make_config(tmp_path, cache_seconds=60.0)
    call_count = 0

    def gen(model: str, q: str):
        nonlocal call_count
        call_count += 1
        return make_response(f"ans-{call_count}", prompt_tokens=1000, output_tokens=0)

    fake_client = FakeGenAIClient(on_generate=gen)
    app = create_app(config=cfg, client=fake_client, clock=clock)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "Q1"})
        assert r1.json() == {"answer": "ans-1"}

        # Within TTL -> cache hit (no new call, no extra cost)
        clock.advance(59.0)
        r2 = client.post("/ask", json={"question": "Q1"})
        assert r2.json() == {"answer": "ans-1"}
        assert call_count == 1

        # Streaming also hits cache
        r2_stream = client.post("/ask", json={"question": "Q1", "stream": True})
        assert parse_sse_events(r2_stream.text) == [json.dumps({"text": "ans-1"}), "[DONE]"]
        assert call_count == 1

        # After TTL -> cache miss (new call)
        clock.advance(2.0)
        r3 = client.post("/ask", json={"question": "Q1"})
        assert r3.json() == {"answer": "ans-2"}
        assert call_count == 2

        expected_total = 2 * (1000 * 1.0 / 1_000_000.0)
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(expected_total)

    logs = read_log_lines(cfg.log_file)
    assert len(logs) == 4
    assert logs[1]["cost_usd"] == 0.0
    assert logs[2]["cost_usd"] == 0.0


def test_never_cache_cutoff_answer_non_streaming(tmp_path):
    cfg = make_config(tmp_path)
    calls = 0

    def gen(model: str, q: str):
        nonlocal calls
        calls += 1
        if calls == 1:
            return make_response("partial...", finish_reason="MAX_TOKENS", prompt_tokens=1000, output_tokens=500)
        return make_response("complete answer", finish_reason="STOP", prompt_tokens=1000, output_tokens=500)

    fake_client = FakeGenAIClient(on_generate=gen)
    app = create_app(config=cfg, client=fake_client)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "Tell a story"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "partial..."}

        # Next person gets a new answer (not cached!)
        r2 = client.post("/ask", json={"question": "Tell a story"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "complete answer"}
        assert calls == 2

        # Third person DOES get the cached complete answer
        r3 = client.post("/ask", json={"question": "Tell a story"})
        assert r3.json() == {"answer": "complete answer"}
        assert calls == 2


def test_never_cache_cutoff_answer_streaming(tmp_path):
    cfg = make_config(tmp_path)
    calls = 0

    def stream(model: str, q: str):
        nonlocal calls
        calls += 1
        current = calls

        async def _gen():
            if current == 1:
                yield make_response("cut ", finish_reason=None, prompt_tokens=None, output_tokens=None)
                yield make_response("off", finish_reason="MAX_TOKENS", prompt_tokens=1000, output_tokens=500)
            else:
                yield make_response("full ", finish_reason=None, prompt_tokens=None, output_tokens=None)
                yield make_response("answer", finish_reason="STOP", prompt_tokens=1000, output_tokens=500)
        return _gen()

    fake_client = FakeGenAIClient(on_stream=stream)
    app = create_app(config=cfg, client=fake_client)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "Long essay", "stream": True})
        assert parse_sse_events(r1.text) == [
            json.dumps({"text": "cut "}),
            json.dumps({"text": "off"}),
            "[DONE]",
        ]

        # Next person gets a fresh call
        r2 = client.post("/ask", json={"question": "Long essay", "stream": True})
        assert parse_sse_events(r2.text) == [
            json.dumps({"text": "full "}),
            json.dumps({"text": "answer"}),
            "[DONE]",
        ]
        assert calls == 2

        # Third person gets cached complete answer
        r3 = client.post("/ask", json={"question": "Long essay"})
        assert r3.json() == {"answer": "full answer"}
        assert calls == 2


def test_second_model_fallback_is_cached_even_while_first_down(tmp_path):
    cfg = make_config(tmp_path)

    def gen(model: str, q: str):
        if model == "gemini-fast":
            raise RuntimeError("first model is down")
        return make_response("backup answer", prompt_tokens=1000, output_tokens=1000)

    fake_client = FakeGenAIClient(on_generate=gen)
    app = create_app(config=cfg, client=fake_client)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "Help"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "backup answer"}

        expected_cost = (1000 * 3.0 + 1000 * 6.0) / 1_000_000.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(expected_cost)
        assert len(fake_client.models.generate_calls) == 2

        # Ask again while first model is STILL down -> served from cache, 0 extra cost, 0 new calls!
        r2 = client.post("/ask", json={"question": "Help"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "backup answer"}
        assert len(fake_client.models.generate_calls) == 2
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(expected_cost)


def test_hedge_counts_cost_of_both_models_when_second_wins(tmp_path):
    cfg = make_config(tmp_path, hedge_delay_seconds=0.05)

    async def gen(model: str, q: str):
        if model == "gemini-fast":
            await asyncio.sleep(0.25)
            return make_response("slow first", prompt_tokens=1000, output_tokens=500)
        await asyncio.sleep(0.02)
        return make_response("fast second", prompt_tokens=2000, output_tokens=1000)

    fake_client = FakeGenAIClient(on_generate=gen)
    app = create_app(config=cfg, client=fake_client)

    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "Race"})
        assert r.status_code == 200
        assert r.json() == {"answer": "fast second"}

    # After TestClient exits, lifespan shutdown has awaited background tasks
    first_cost = (1000 * 1.0 + 500 * 2.0) / 1_000_000.0
    second_cost = (2000 * 3.0 + 1000 * 6.0) / 1_000_000.0
    total_expected = first_cost + second_cost

    assert app.state.service.total_cost_usd == pytest.approx(total_expected)
    logs = read_log_lines(cfg.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(total_expected)


def test_hedge_counts_cost_of_both_models_when_first_wins_after_hedge(tmp_path):
    cfg = make_config(tmp_path, hedge_delay_seconds=0.05)

    async def gen(model: str, q: str):
        if model == "gemini-fast":
            await asyncio.sleep(0.10)
            return make_response("first wins", prompt_tokens=1000, output_tokens=500)
        await asyncio.sleep(0.20)
        return make_response("second loses", prompt_tokens=2000, output_tokens=1000)

    fake_client = FakeGenAIClient(on_generate=gen)
    app = create_app(config=cfg, client=fake_client)

    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "Race 2"})
        assert r.status_code == 200
        assert r.json() == {"answer": "first wins"}

    first_cost = (1000 * 1.0 + 500 * 2.0) / 1_000_000.0
    second_cost = (2000 * 3.0 + 1000 * 6.0) / 1_000_000.0
    total_expected = first_cost + second_cost

    assert app.state.service.total_cost_usd == pytest.approx(total_expected)
    logs = read_log_lines(cfg.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(total_expected)


def test_streaming_hedge_counts_cost_of_losing_stream(tmp_path):
    cfg = make_config(tmp_path, hedge_delay_seconds=0.05)

    def stream(model: str, q: str):
        async def _gen():
            if model == "gemini-fast":
                await asyncio.sleep(0.20)
                yield make_response("slow ", finish_reason=None, prompt_tokens=None, output_tokens=None)
                yield make_response("first", finish_reason="STOP", prompt_tokens=1000, output_tokens=500)
            else:
                await asyncio.sleep(0.01)
                yield make_response("fast ", finish_reason=None, prompt_tokens=None, output_tokens=None)
                yield make_response("second", finish_reason="STOP", prompt_tokens=2000, output_tokens=1000)
        return _gen()

    fake_client = FakeGenAIClient(on_stream=stream)
    app = create_app(config=cfg, client=fake_client)

    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "Stream race", "stream": True})
        assert r.status_code == 200
        assert parse_sse_events(r.text) == [
            json.dumps({"text": "fast "}),
            json.dumps({"text": "second"}),
            "[DONE]",
        ]

    first_cost = (1000 * 1.0 + 500 * 2.0) / 1_000_000.0
    second_cost = (2000 * 3.0 + 1000 * 6.0) / 1_000_000.0
    total_expected = first_cost + second_cost

    assert app.state.service.total_cost_usd == pytest.approx(total_expected)
    logs = read_log_lines(cfg.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(total_expected)


def test_two_concurrent_requests_on_just_expired_cache_both_succeed(tmp_path):
    clock = FakeClock(500.0)
    cfg = make_config(tmp_path, cache_seconds=10.0)
    calls = 0

    async def gen(model: str, q: str):
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.05)
        return make_response(f"fresh-{calls}", prompt_tokens=1000, output_tokens=500)

    fake_client = FakeGenAIClient(on_generate=gen)
    app = create_app(config=cfg, client=fake_client, clock=clock)

    async def run():
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
                r0 = await ac.post("/ask", json={"question": "Expire me"})
                assert r0.status_code == 200
                assert r0.json() == {"answer": "fresh-1"}

                # Expire the cached entry
                clock.advance(11.0)

                # Fire 2 concurrent requests on the just-expired key
                r1, r2 = await asyncio.gather(
                    ac.post("/ask", json={"question": "Expire me"}),
                    ac.post("/ask", json={"question": "Expire me"}),
                )
                assert r1.status_code == 200
                assert r2.status_code == 200
                assert r1.json()["answer"].startswith("fresh-")
                assert r2.json()["answer"].startswith("fresh-")

    asyncio.run(run())


def test_caller_leaves_before_first_words_streaming_still_logs_and_counts_cost(tmp_path):
    cfg = make_config(tmp_path, hedge_delay_seconds=1.0)
    first_chunk_gate = asyncio.Event()
    disconnect_gate = asyncio.Event()

    def stream(model: str, q: str):
        async def _gen():
            await first_chunk_gate.wait()
            yield make_response("delayed words", finish_reason="STOP", prompt_tokens=1000, output_tokens=500)
        return _gen()

    fake_client = FakeGenAIClient(on_stream=stream)
    app = create_app(config=cfg, client=fake_client)

    async def run():
        async with app.router.lifespan_context(app):
            body = json.dumps({"question": "Abandon me", "stream": True}).encode("utf-8")
            sent_body = False
            sent_messages: list[dict[str, Any]] = []

            async def receive():
                nonlocal sent_body
                if not sent_body:
                    sent_body = True
                    return {"type": "http.request", "body": body, "more_body": False}
                await disconnect_gate.wait()
                return {"type": "http.disconnect"}

            async def send(message):
                sent_messages.append(message)
                # As soon as response headers are sent (before any words), caller leaves!
                if message["type"] == "http.response.start":
                    disconnect_gate.set()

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
            }

            await app(scope, receive, send)
            # Confirm no SSE text chunks were sent before disconnect
            body_chunks = [m.get("body", b"") for m in sent_messages if m["type"] == "http.response.body"]
            assert b"delayed words" not in b"".join(body_chunks)

            # Now let the model finish producing its answer in the background
            first_chunk_gate.set()
            await app.state.service.wait_for_background_tasks(timeout=5.0)

            expected_cost = (1000 * 1.0 + 500 * 2.0) / 1_000_000.0
            assert app.state.service.total_cost_usd == pytest.approx(expected_cost)

    asyncio.run(run())

    expected_cost = (1000 * 1.0 + 500 * 2.0) / 1_000_000.0
    logs = read_log_lines(cfg.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(expected_cost)


def test_caller_leaves_before_first_words_non_streaming_still_logs_and_counts_cost(tmp_path):
    cfg = make_config(tmp_path, hedge_delay_seconds=1.0)
    gate = asyncio.Event()

    async def gen(model: str, q: str):
        await gate.wait()
        return make_response("late answer", prompt_tokens=1000, output_tokens=500)

    fake_client = FakeGenAIClient(on_generate=gen)
    app = create_app(config=cfg, client=fake_client)

    async def run():
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
                req_task = asyncio.create_task(
                    ac.post("/ask", json={"question": "Cancel me"})
                )
                await asyncio.sleep(0.05)
                req_task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await req_task

                # Let the in-flight model call finish
                gate.set()
                await app.state.service.wait_for_background_tasks(timeout=5.0)

                expected_cost = (1000 * 1.0 + 500 * 2.0) / 1_000_000.0
                stats = (await ac.get("/stats")).json()
                assert stats["total_cost_usd"] == pytest.approx(expected_cost)

    asyncio.run(run())

    expected_cost = (1000 * 1.0 + 500 * 2.0) / 1_000_000.0
    logs = read_log_lines(cfg.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(expected_cost)


def test_one_model_answers_and_other_blocks_prompt_first_blocks(tmp_path):
    cfg = make_config(tmp_path)

    def gen(model: str, q: str):
        if model == "gemini-fast":
            return make_response(
                None,
                finish_reason=None,
                block_reason="SAFETY",
                prompt_tokens=1000,
                output_tokens=None,
            )
        return make_response("safe answer", prompt_tokens=1000, output_tokens=500)

    fake_client = FakeGenAIClient(on_generate=gen)
    app = create_app(config=cfg, client=fake_client)

    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "Edgy prompt"})
        assert r.status_code == 200
        assert r.json() == {"answer": "safe answer"}

        first_cost = (1000 * 1.0) / 1_000_000.0
        second_cost = (1000 * 3.0 + 500 * 6.0) / 1_000_000.0
        expected_total = first_cost + second_cost

        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(expected_total)

    logs = read_log_lines(cfg.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(expected_total)


def test_one_model_answers_and_other_blocks_prompt_during_hedge(tmp_path):
    cfg = make_config(tmp_path, hedge_delay_seconds=0.05)

    async def gen(model: str, q: str):
        if model == "gemini-fast":
            await asyncio.sleep(0.15)
            return make_response("first answered", prompt_tokens=1000, output_tokens=500)
        await asyncio.sleep(0.01)
        # Second model blocks the prompt immediately with no usage metadata
        return make_response(
            None,
            finish_reason=None,
            block_reason="SAFETY",
            prompt_tokens=None,
            output_tokens=None,
        )

    fake_client = FakeGenAIClient(on_generate=gen)
    app = create_app(config=cfg, client=fake_client)

    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "Hedged block"})
        assert r.status_code == 200
        assert r.json() == {"answer": "first answered"}

        expected_cost = (1000 * 1.0 + 500 * 2.0) / 1_000_000.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(expected_cost)

    logs = read_log_lines(cfg.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(expected_cost)


def test_one_model_answers_and_other_blocks_prompt_streaming(tmp_path):
    cfg = make_config(tmp_path, hedge_delay_seconds=0.05)

    def stream(model: str, q: str):
        async def _gen():
            if model == "gemini-fast":
                yield make_response(
                    None,
                    finish_reason=None,
                    block_reason="SAFETY",
                    prompt_tokens=500,
                    output_tokens=None,
                )
            else:
                yield make_response("allowed ", finish_reason=None, prompt_tokens=None, output_tokens=None)
                yield make_response("answer", finish_reason="STOP", prompt_tokens=1000, output_tokens=500)
        return _gen()

    fake_client = FakeGenAIClient(on_stream=stream)
    app = create_app(config=cfg, client=fake_client)

    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "Stream block", "stream": True})
        assert r.status_code == 200
        assert parse_sse_events(r.text) == [
            json.dumps({"text": "allowed "}),
            json.dumps({"text": "answer"}),
            "[DONE]",
        ]

        first_cost = (500 * 1.0) / 1_000_000.0
        second_cost = (1000 * 3.0 + 500 * 6.0) / 1_000_000.0
        expected_total = first_cost + second_cost
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(expected_total)

    logs = read_log_lines(cfg.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(expected_total)


def test_both_models_fail_returns_502_and_logs(tmp_path):
    cfg = make_config(tmp_path)

    def gen(model: str, q: str):
        raise RuntimeError(f"{model} crashed")

    fake_client = FakeGenAIClient(on_generate=gen)
    app = create_app(config=cfg, client=fake_client)

    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "Doomed"})
        assert r.status_code == 502
        assert client.get("/stats").json() == {"total_cost_usd": 0.0}

    logs = read_log_lines(cfg.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == 0.0
