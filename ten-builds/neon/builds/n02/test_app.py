from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Optional

from fastapi.testclient import TestClient
from google.genai import types
import httpx
import pytest

from app import Settings, create_app


def make_response(
    text: Optional[str],
    *,
    finish_reason: Optional[types.FinishReason] = types.FinishReason.STOP,
    prompt_tokens: int = 100,
    output_tokens: int = 50,
    thoughts_tokens: Optional[int] = None,
    block_reason: Optional[types.BlockedReason] = None,
) -> types.GenerateContentResponse:
    candidates = None
    if text is not None and block_reason is None:
        candidates = [
            types.Candidate(
                content=types.Content(
                    role="model",
                    parts=[types.Part(text=text)],
                ),
                finish_reason=finish_reason,
            )
        ]

    prompt_feedback = None
    if block_reason is not None:
        prompt_feedback = types.GenerateContentResponsePromptFeedback(
            block_reason=block_reason
        )

    usage = types.GenerateContentResponseUsageMetadata(
        prompt_token_count=prompt_tokens,
        candidates_token_count=output_tokens,
        thoughts_token_count=thoughts_tokens,
        total_token_count=prompt_tokens + output_tokens + (thoughts_tokens or 0),
    )

    return types.GenerateContentResponse(
        candidates=candidates,
        prompt_feedback=prompt_feedback,
        usage_metadata=usage,
    )


class FakeAsyncModels:
    def __init__(
        self,
        *,
        on_generate: Optional[Callable[[str, str], Any]] = None,
        on_stream: Optional[Callable[[str, str], AsyncIterator[Any]]] = None,
    ) -> None:
        self.on_generate = on_generate
        self.on_stream = on_stream
        self.calls: list[tuple[str, str, str]] = []

    async def generate_content(
        self, *, model: str, contents: str, config: Any = None
    ) -> types.GenerateContentResponse:
        self.calls.append(("generate_content", model, contents))
        assert self.on_generate is not None
        return await self.on_generate(model, contents)

    async def generate_content_stream(
        self, *, model: str, contents: str, config: Any = None
    ) -> AsyncIterator[types.GenerateContentResponse]:
        self.calls.append(("generate_content_stream", model, contents))
        assert self.on_stream is not None
        return self.on_stream(model, contents)


class FakeClient:
    def __init__(
        self,
        *,
        on_generate: Optional[Callable[[str, str], Any]] = None,
        on_stream: Optional[Callable[[str, str], AsyncIterator[Any]]] = None,
    ) -> None:
        self.models_impl = FakeAsyncModels(on_generate=on_generate, on_stream=on_stream)

        class _Aio:
            def __init__(self, models: FakeAsyncModels) -> None:
                self.models = models

        self.aio = _Aio(self.models_impl)


def make_settings(
    tmp_path: Path,
    *,
    cache_seconds: float = 3600.0,
    hedge_delay_seconds: float = 0.08,
) -> Settings:
    return Settings(
        first_model="model-first",
        second_model="model-second",
        first_price_in=1.0,    # $1 / 1M input tokens
        first_price_out=2.0,   # $2 / 1M output tokens
        second_price_in=10.0,  # $10 / 1M input tokens
        second_price_out=20.0, # $20 / 1M output tokens
        cache_seconds=cache_seconds,
        log_file=str(tmp_path / "requests.jsonl"),
        hedge_delay_seconds=hedge_delay_seconds,
    )


def read_log_lines(log_file: str) -> list[dict[str, Any]]:
    path = Path(log_file)
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def parse_sse(body: str) -> tuple[list[str], bool]:
    texts: list[str] = []
    saw_done = False
    for raw_line in body.splitlines():
        if not raw_line.startswith("data: "):
            continue
        payload = raw_line[len("data: "):]
        if payload == "[DONE]":
            saw_done = True
            break
        texts.append(json.loads(payload)["text"])
    return texts, saw_done


def test_settings_from_env_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FIRST_MODEL", "gemini-a")
    monkeypatch.setenv("SECOND_MODEL", "gemini-b")
    monkeypatch.setenv("FIRST_PRICE_IN", "0.5")
    monkeypatch.setenv("FIRST_PRICE_OUT", "1.5")
    monkeypatch.setenv("SECOND_PRICE_IN", "2.0")
    monkeypatch.setenv("SECOND_PRICE_OUT", "4.0")
    monkeypatch.delenv("CACHE_SECONDS", raising=False)
    monkeypatch.setenv("LOG_FILE", "/tmp/test.jsonl")

    s = Settings.from_env()
    assert s.first_model == "gemini-a"
    assert s.second_model == "gemini-b"
    assert s.first_price_in == 0.5
    assert s.first_price_out == 1.5
    assert s.second_price_in == 2.0
    assert s.second_price_out == 4.0
    assert s.cache_seconds == 3600.0
    assert s.log_file == "/tmp/test.jsonl"
    assert s.hedge_delay_seconds == 2.0


def test_basic_ask_cache_and_stats(tmp_path: Path) -> None:
    async def on_generate(model: str, question: str):
        return make_response(
            f"answer from {model} for {question}",
            prompt_tokens=1_000,
            output_tokens=500,
        )

    client_mock = FakeClient(on_generate=on_generate)
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=client_mock)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "What is 2+2?"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "answer from model-first for What is 2+2?"}

        # Second call hits cache -> no second model call, cost 0
        r2 = client.post("/ask", json={"question": "What is 2+2?"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "answer from model-first for What is 2+2?"}

        # Streaming request for same question also hits cache
        r3 = client.post("/ask", json={"question": "What is 2+2?", "stream": True})
        assert r3.status_code == 200
        pieces, done = parse_sse(r3.text)
        assert done is True
        assert "".join(pieces) == "answer from model-first for What is 2+2?"

        expected_cost = (1_000 * 1.0 + 500 * 2.0) / 1_000_000.0
        stats = client.get("/stats").json()
        assert stats["total_cost_usd"] == pytest.approx(expected_cost)

    assert len(client_mock.models_impl.calls) == 1
    logs = read_log_lines(settings.log_file)
    assert len(logs) == 3
    assert logs[0]["cost_usd"] == pytest.approx(expected_cost)
    assert logs[1]["cost_usd"] == pytest.approx(0.0)
    assert logs[2]["cost_usd"] == pytest.approx(0.0)


def test_streaming_ask_and_cache(tmp_path: Path) -> None:
    async def on_stream(model: str, question: str):
        yield make_response("Hello ", finish_reason=None, prompt_tokens=200, output_tokens=10)
        yield make_response("world!", finish_reason=types.FinishReason.STOP, prompt_tokens=200, output_tokens=25)

    client_mock = FakeClient(on_stream=on_stream)
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=client_mock)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "greet", "stream": True})
        assert r1.status_code == 200
        pieces, done = parse_sse(r1.text)
        assert pieces == ["Hello ", "world!"]
        assert done is True

        # Cached for non-stream request too
        r2 = client.post("/ask", json={"question": "greet"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "Hello world!"}

        expected_cost = (200 * 1.0 + 25 * 2.0) / 1_000_000.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(expected_cost)

    assert len(client_mock.models_impl.calls) == 1
    logs = read_log_lines(settings.log_file)
    assert len(logs) == 2
    assert logs[0]["cost_usd"] == pytest.approx(expected_cost)
    assert logs[1]["cost_usd"] == pytest.approx(0.0)


def test_never_cache_cutoff_answer_non_stream(tmp_path: Path) -> None:
    counter = {"n": 0}

    async def on_generate(model: str, question: str):
        counter["n"] += 1
        if counter["n"] == 1:
            return make_response(
                "partial cut-off...",
                finish_reason=types.FinishReason.MAX_TOKENS,
                prompt_tokens=100,
                output_tokens=100,
            )
        return make_response(
            "complete fresh answer",
            finish_reason=types.FinishReason.STOP,
            prompt_tokens=100,
            output_tokens=120,
        )

    client_mock = FakeClient(on_generate=on_generate)
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=client_mock)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "explain everything"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "partial cut-off..."}

        # Must NOT have been cached -> next caller gets a fresh call
        r2 = client.post("/ask", json={"question": "explain everything"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "complete fresh answer"}

        # Third caller gets the cached complete answer
        r3 = client.post("/ask", json={"question": "explain everything"})
        assert r3.status_code == 200
        assert r3.json() == {"answer": "complete fresh answer"}

    assert len(client_mock.models_impl.calls) == 2


def test_never_cache_cutoff_answer_stream(tmp_path: Path) -> None:
    counter = {"n": 0}

    async def on_stream(model: str, question: str):
        counter["n"] += 1
        if counter["n"] == 1:
            yield make_response("cut ", finish_reason=None, prompt_tokens=100, output_tokens=50)
            yield make_response("off", finish_reason=types.FinishReason.MAX_TOKENS, prompt_tokens=100, output_tokens=100)
        else:
            yield make_response("full ", finish_reason=None, prompt_tokens=100, output_tokens=50)
            yield make_response("answer", finish_reason=types.FinishReason.STOP, prompt_tokens=100, output_tokens=100)

    client_mock = FakeClient(on_stream=on_stream)
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=client_mock)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "long story", "stream": True})
        pieces1, done1 = parse_sse(r1.text)
        assert "".join(pieces1) == "cut off"
        assert done1 is True

        r2 = client.post("/ask", json={"question": "long story", "stream": True})
        pieces2, done2 = parse_sse(r2.text)
        assert "".join(pieces2) == "full answer"
        assert done2 is True

        r3 = client.post("/ask", json={"question": "long story"})
        assert r3.json() == {"answer": "full answer"}

    assert len(client_mock.models_impl.calls) == 2


def test_second_model_answer_is_cached_while_first_still_down(tmp_path: Path) -> None:
    async def on_generate(model: str, question: str):
        if model == "model-first":
            raise RuntimeError("first model is down")
        return make_response(
            "backup answer",
            prompt_tokens=500,
            output_tokens=200,
        )

    client_mock = FakeClient(on_generate=on_generate)
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=client_mock)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "status?"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "backup answer"}

        # Ask again while first model is still down: served from cache, 0 extra calls!
        r2 = client.post("/ask", json={"question": "status?"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "backup answer"}

        expected_cost = (500 * 10.0 + 200 * 20.0) / 1_000_000.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(expected_cost)

    # Only the initial first+second attempt; second request made zero calls
    assert len(client_mock.models_impl.calls) == 2
    logs = read_log_lines(settings.log_file)
    assert len(logs) == 2
    assert logs[0]["cost_usd"] == pytest.approx(expected_cost)
    assert logs[1]["cost_usd"] == pytest.approx(0.0)


def test_hedge_counts_cost_of_both_started_models_non_stream(tmp_path: Path) -> None:
    first_finished = asyncio.Event()

    async def on_generate(model: str, question: str):
        if model == "model-first":
            await asyncio.sleep(0.25)
            first_finished.set()
            return make_response("slow first", prompt_tokens=1_000, output_tokens=1_000)
        await asyncio.sleep(0.02)
        return make_response("fast second", prompt_tokens=500, output_tokens=500)

    client_mock = FakeClient(on_generate=on_generate)
    settings = make_settings(tmp_path, hedge_delay_seconds=0.05)
    app = create_app(settings=settings, client=client_mock)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "race"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "fast second"}

    # After lifespan shutdown waits for background tasks, both costs are counted
    cost_first = (1_000 * 1.0 + 1_000 * 2.0) / 1_000_000.0
    cost_second = (500 * 10.0 + 500 * 20.0) / 1_000_000.0
    expected_total = cost_first + cost_second

    assert app.state.service.stats.total_cost_usd == pytest.approx(expected_total)
    logs = read_log_lines(settings.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(expected_total)


def test_hedge_counts_cost_of_both_started_models_stream(tmp_path: Path) -> None:
    async def on_stream(model: str, question: str):
        if model == "model-first":
            await asyncio.sleep(0.25)
            yield make_response("slow ", finish_reason=None, prompt_tokens=1_000, output_tokens=500)
            yield make_response("first", finish_reason=types.FinishReason.STOP, prompt_tokens=1_000, output_tokens=1_000)
        else:
            await asyncio.sleep(0.02)
            yield make_response("fast ", finish_reason=None, prompt_tokens=500, output_tokens=200)
            yield make_response("second", finish_reason=types.FinishReason.STOP, prompt_tokens=500, output_tokens=500)

    client_mock = FakeClient(on_stream=on_stream)
    settings = make_settings(tmp_path, hedge_delay_seconds=0.05)
    app = create_app(settings=settings, client=client_mock)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "stream-race", "stream": True})
        assert r1.status_code == 200
        pieces, done = parse_sse(r1.text)
        assert pieces == ["fast ", "second"]
        assert done is True

    cost_first = (1_000 * 1.0 + 1_000 * 2.0) / 1_000_000.0
    cost_second = (500 * 10.0 + 500 * 20.0) / 1_000_000.0
    expected_total = cost_first + cost_second

    assert app.state.service.stats.total_cost_usd == pytest.approx(expected_total)
    logs = read_log_lines(settings.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(expected_total)


def test_two_concurrent_requests_on_expired_cache_both_succeed(tmp_path: Path) -> None:
    now = {"t": 100.0}
    calls = {"n": 0}

    async def on_generate(model: str, question: str):
        calls["n"] += 1
        n = calls["n"]
        await asyncio.sleep(0.03)
        return make_response(f"answer-{n}", prompt_tokens=100, output_tokens=50)

    client_mock = FakeClient(on_generate=on_generate)
    settings = make_settings(tmp_path, cache_seconds=10.0)
    app = create_app(settings=settings, client=client_mock, clock=lambda: now["t"])

    async def _run() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            # Populate cache at t=100
            r0 = await ac.post("/ask", json={"question": "expiring"})
            assert r0.status_code == 200
            assert r0.json() == {"answer": "answer-1"}

            # Advance clock past expiry (t=111)
            now["t"] = 111.0

            # Launch 2 concurrent requests meeting on the expired entry
            r1, r2 = await asyncio.gather(
                ac.post("/ask", json={"question": "expiring"}),
                ac.post("/ask", json={"question": "expiring"}),
            )
            assert r1.status_code == 200
            assert r2.status_code == 200
            assert r1.json()["answer"].startswith("answer-")
            assert r2.json()["answer"].startswith("answer-")

    asyncio.run(_run())
    logs = read_log_lines(settings.log_file)
    assert len(logs) == 3


def test_caller_leaves_before_first_words_still_logs_and_counts_cost(tmp_path: Path) -> None:
    async def on_stream(model: str, question: str):
        await asyncio.sleep(0.15)
        yield make_response("delayed ", finish_reason=None, prompt_tokens=1_000, output_tokens=200)
        yield make_response("words", finish_reason=types.FinishReason.STOP, prompt_tokens=1_000, output_tokens=400)

    client_mock = FakeClient(on_stream=on_stream)
    settings = make_settings(tmp_path, hedge_delay_seconds=1.0)
    app = create_app(settings=settings, client=client_mock)

    async def _run() -> None:
        # Simulate ASGI client disconnecting before the first words arrive
        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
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
        body = json.dumps({"question": "hello", "stream": True}).encode("utf-8")
        sent_body = False

        async def receive():
            nonlocal sent_body
            if not sent_body:
                sent_body = True
                return {"type": "http.request", "body": body, "more_body": False}
            # Disconnect after 0.03s (well before model's 0.15s first word)
            await asyncio.sleep(0.03)
            return {"type": "http.disconnect"}

        sent_messages: list[dict[str, Any]] = []

        async def send(message: dict[str, Any]):
            sent_messages.append(message)

        await app(scope, receive, send)

        # Wait for the background model call & log finalizer to finish
        tasks = list(app.state.service.background_tasks)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

        # No text chunks should have been sent to the disconnected client
        body_chunks = [m.get("body", b"") for m in sent_messages if m["type"] == "http.response.body"]
        assert b"delayed" not in b"".join(body_chunks)

    asyncio.run(_run())

    expected_cost = (1_000 * 1.0 + 400 * 2.0) / 1_000_000.0
    assert app.state.service.stats.total_cost_usd == pytest.approx(expected_cost)
    logs = read_log_lines(settings.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(expected_cost)


def test_one_model_answers_other_blocks_prompt_cost_still_in_total(tmp_path: Path) -> None:
    # Case 1: first blocks prompt, second answers
    async def on_generate_first_blocks(model: str, question: str):
        if model == "model-first":
            return make_response(
                None,
                block_reason=types.BlockedReason.SAFETY,
                prompt_tokens=100,
                output_tokens=0,
            )
        return make_response(
            "safe answer from second",
            prompt_tokens=100,
            output_tokens=200,
        )

    client1 = FakeClient(on_generate=on_generate_first_blocks)
    settings1 = make_settings(tmp_path / "case1", hedge_delay_seconds=0.5)
    app1 = create_app(settings=settings1, client=client1)

    with TestClient(app1) as client:
        r = client.post("/ask", json={"question": "edgy prompt"})
        assert r.status_code == 200
        assert r.json() == {"answer": "safe answer from second"}

        cost_first = (100 * 1.0) / 1_000_000.0
        cost_second = (100 * 10.0 + 200 * 20.0) / 1_000_000.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(
            cost_first + cost_second
        )

    logs1 = read_log_lines(settings1.log_file)
    assert len(logs1) == 1
    assert logs1[0]["cost_usd"] == pytest.approx(cost_first + cost_second)

    # Case 2: first is slow then answers; second starts after hedge delay and blocks prompt
    async def on_generate_second_blocks(model: str, question: str):
        if model == "model-first":
            await asyncio.sleep(0.15)
            return make_response(
                "answer from first",
                prompt_tokens=300,
                output_tokens=400,
            )
        return make_response(
            None,
            block_reason=types.BlockedReason.SAFETY,
            prompt_tokens=300,
            output_tokens=0,
        )

    client2 = FakeClient(on_generate=on_generate_second_blocks)
    settings2 = make_settings(tmp_path / "case2", hedge_delay_seconds=0.05)
    app2 = create_app(settings=settings2, client=client2)

    with TestClient(app2) as client:
        r = client.post("/ask", json={"question": "edgy prompt 2"})
        assert r.status_code == 200
        assert r.json() == {"answer": "answer from first"}

        cost_first = (300 * 1.0 + 400 * 2.0) / 1_000_000.0
        cost_second = (300 * 10.0) / 1_000_000.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(
            cost_first + cost_second
        )

    logs2 = read_log_lines(settings2.log_file)
    assert len(logs2) == 1
    assert logs2[0]["cost_usd"] == pytest.approx(cost_first + cost_second)


def test_stream_one_model_answers_other_blocks_prompt(tmp_path: Path) -> None:
    async def on_stream(model: str, question: str):
        if model == "model-first":
            yield make_response(
                None,
                block_reason=types.BlockedReason.SAFETY,
                prompt_tokens=150,
                output_tokens=0,
            )
            return
        yield make_response("safe ", finish_reason=None, prompt_tokens=150, output_tokens=50)
        yield make_response("stream", finish_reason=types.FinishReason.STOP, prompt_tokens=150, output_tokens=100)

    client_mock = FakeClient(on_stream=on_stream)
    settings = make_settings(tmp_path, hedge_delay_seconds=0.5)
    app = create_app(settings=settings, client=client_mock)

    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "edgy stream", "stream": True})
        assert r.status_code == 200
        pieces, done = parse_sse(r.text)
        assert pieces == ["safe ", "stream"]
        assert done is True

        cost_first = (150 * 1.0) / 1_000_000.0
        cost_second = (150 * 10.0 + 100 * 20.0) / 1_000_000.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(
            cost_first + cost_second
        )

    logs = read_log_lines(settings.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(cost_first + cost_second)


def test_caller_cancels_non_stream_before_answer_still_logs_and_counts_cost(tmp_path: Path) -> None:
    async def on_generate(model: str, question: str):
        await asyncio.sleep(0.15)
        return make_response("eventual answer", prompt_tokens=800, output_tokens=200)

    client_mock = FakeClient(on_generate=on_generate)
    settings = make_settings(tmp_path, hedge_delay_seconds=1.0)
    app = create_app(settings=settings, client=client_mock)

    async def _run() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            task = asyncio.create_task(ac.post("/ask", json={"question": "cancel me"}))
            await asyncio.sleep(0.03)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

        tasks = list(app.state.service.background_tasks)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    asyncio.run(_run())

    expected_cost = (800 * 1.0 + 200 * 2.0) / 1_000_000.0
    assert app.state.service.stats.total_cost_usd == pytest.approx(expected_cost)
    logs = read_log_lines(settings.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(expected_cost)

