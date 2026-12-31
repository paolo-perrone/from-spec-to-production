from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from google import genai
from google.genai import types

from app import create_app
from service import Settings


def make_response(
    text: str | None,
    *,
    finish_reason: str | None = "STOP",
    prompt_tokens: int = 100,
    candidates_tokens: int = 50,
    block_reason: str | None = None,
    include_usage: bool = True,
) -> types.GenerateContentResponse:
    candidates = None
    if text is not None or (finish_reason is not None and block_reason is None):
        parts = [types.Part(text=text)] if text is not None else []
        candidates = [
            types.Candidate(
                content=types.Content(parts=parts, role="model") if parts else None,
                finish_reason=finish_reason,
            )
        ]
    prompt_feedback = (
        types.GenerateContentResponsePromptFeedback(block_reason=block_reason)
        if block_reason is not None
        else None
    )
    usage = (
        types.GenerateContentResponseUsageMetadata(
            prompt_token_count=prompt_tokens,
            candidates_token_count=candidates_tokens,
        )
        if include_usage
        else None
    )
    return types.GenerateContentResponse(
        candidates=candidates,
        prompt_feedback=prompt_feedback,
        usage_metadata=usage,
    )


def read_log_lines(log_file: Path) -> list[dict[str, Any]]:
    if not log_file.exists():
        return []
    return [
        json.loads(line)
        for line in log_file.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def parse_sse(body: str) -> list[str]:
    events: list[str] = []
    for block in body.split("\n\n"):
        block = block.strip()
        if block.startswith("data: "):
            events.append(block[len("data: ") :])
    return events


class FakeAsyncModels:
    def __init__(self, generate_fn, stream_fn=None):
        self._generate_fn = generate_fn
        self._stream_fn = stream_fn

    async def generate_content(self, *, model: str, contents: Any, config: Any = None):
        return await self._generate_fn(model, contents)

    async def generate_content_stream(
        self, *, model: str, contents: Any, config: Any = None
    ):
        assert self._stream_fn is not None
        return self._stream_fn(model, contents)


class FakeGenAIClient:
    def __init__(self, generate_fn=None, stream_fn=None):
        self.aio = type("Aio", (), {"models": FakeAsyncModels(generate_fn, stream_fn)})()


def make_settings(
    tmp_path: Path,
    *,
    cache_seconds: float = 3600.0,
    hedge_delay_seconds: float = 0.15,
) -> Settings:
    return Settings(
        first_model="model-first",
        second_model="model-second",
        first_price_in=1.0,
        first_price_out=2.0,
        second_price_in=10.0,
        second_price_out=20.0,
        cache_seconds=cache_seconds,
        log_file=str(tmp_path / "requests.jsonl"),
        hedge_delay_seconds=hedge_delay_seconds,
    )


def test_settings_defaults_from_env(monkeypatch, tmp_path):
    monkeypatch.delenv("CACHE_SECONDS", raising=False)
    monkeypatch.setenv("FIRST_MODEL", "m1")
    monkeypatch.setenv("SECOND_MODEL", "m2")
    monkeypatch.setenv("FIRST_PRICE_IN", "0.5")
    monkeypatch.setenv("FIRST_PRICE_OUT", "1.5")
    monkeypatch.setenv("SECOND_PRICE_IN", "2.0")
    monkeypatch.setenv("SECOND_PRICE_OUT", "4.0")
    monkeypatch.setenv("LOG_FILE", str(tmp_path / "log.jsonl"))

    s = Settings.from_env()
    assert s.cache_seconds == 3600.0
    assert s.hedge_delay_seconds == 2.0
    assert s.first_model == "m1"
    assert s.second_model == "m2"
    assert s.first_price_in == 0.5
    assert s.second_price_out == 4.0


def test_basic_ask_and_caching_and_stats(tmp_path):
    calls: list[tuple[str, str]] = []

    async def gen(model: str, contents: str):
        calls.append((model, contents))
        return make_response(
            "Paris",
            prompt_tokens=1000,
            candidates_tokens=500,
        )

    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=FakeGenAIClient(generate_fn=gen))
    log_file = Path(settings.log_file)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "Capital of France?"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "Paris"}
        assert calls == [("model-first", "Capital of France?")]

        # Cost: (1000 * 1.0 + 500 * 2.0) / 1_000_000 = 0.002
        expected_cost = (1000 * 1.0 + 500 * 2.0) / 1_000_000.0
        stats = client.get("/stats").json()
        assert stats["total_cost_usd"] == pytest.approx(expected_cost)

        # Second identical question hits cache (no extra model call, 0 cost)
        r2 = client.post("/ask", json={"question": "Capital of France?"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "Paris"}
        assert len(calls) == 1

        stats2 = client.get("/stats").json()
        assert stats2["total_cost_usd"] == pytest.approx(expected_cost)

    lines = read_log_lines(log_file)
    assert len(lines) == 2
    assert lines[0]["cost_usd"] == pytest.approx(expected_cost)
    assert lines[1]["cost_usd"] == 0.0
    assert lines[1]["cached"] is True


def test_streaming_sse_and_cached_stream(tmp_path):
    calls: list[str] = []

    def stream_fn(model: str, contents: str):
        calls.append(model)

        async def _iter():
            yield make_response("Hello ", finish_reason=None, include_usage=False)
            yield make_response(
                "world!",
                finish_reason="STOP",
                prompt_tokens=200,
                candidates_tokens=100,
            )

        return _iter()

    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=FakeGenAIClient(stream_fn=stream_fn))
    log_file = Path(settings.log_file)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "greet", "stream": True})
        assert r1.status_code == 200
        assert "text/event-stream" in r1.headers["content-type"]
        events = parse_sse(r1.text)
        assert events == [
            json.dumps({"text": "Hello "}),
            json.dumps({"text": "world!"}),
            "[DONE]",
        ]
        assert calls == ["model-first"]

        expected_cost = (200 * 1.0 + 100 * 2.0) / 1_000_000.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(
            expected_cost
        )

        # Cached streaming response still returns SSE with 0 extra cost
        r2 = client.post("/ask", json={"question": "greet", "stream": True})
        assert r2.status_code == 200
        assert parse_sse(r2.text) == [
            json.dumps({"text": "Hello world!"}),
            "[DONE]",
        ]
        assert len(calls) == 1
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(
            expected_cost
        )

    lines = read_log_lines(log_file)
    assert len(lines) == 2
    assert lines[0]["cost_usd"] == pytest.approx(expected_cost)
    assert lines[1]["cost_usd"] == 0.0


def test_never_cache_cutoff_answer_non_streaming(tmp_path):
    attempt = 0

    async def gen(model: str, contents: str):
        nonlocal attempt
        attempt += 1
        if attempt == 1:
            return make_response(
                "Cut off ans",
                finish_reason="MAX_TOKENS",
                prompt_tokens=100,
                candidates_tokens=50,
            )
        return make_response(
            "Complete answer",
            finish_reason="STOP",
            prompt_tokens=100,
            candidates_tokens=80,
        )

    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=FakeGenAIClient(generate_fn=gen))

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "explain everything"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "Cut off ans"}

        # Next caller must NOT get the cut-off answer; must call the model again
        r2 = client.post("/ask", json={"question": "explain everything"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "Complete answer"}
        assert attempt == 2

        # Third caller gets cached complete answer
        r3 = client.post("/ask", json={"question": "explain everything"})
        assert r3.status_code == 200
        assert r3.json() == {"answer": "Complete answer"}
        assert attempt == 2


def test_never_cache_cutoff_answer_streaming(tmp_path):
    attempt = 0

    def stream_fn(model: str, contents: str):
        nonlocal attempt
        attempt += 1
        cur = attempt

        async def _iter():
            if cur == 1:
                yield make_response("part ", finish_reason=None, include_usage=False)
                yield make_response(
                    "cut",
                    finish_reason="MAX_TOKENS",
                    prompt_tokens=100,
                    candidates_tokens=40,
                )
            else:
                yield make_response(
                    "full answer",
                    finish_reason="STOP",
                    prompt_tokens=100,
                    candidates_tokens=60,
                )

        return _iter()

    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=FakeGenAIClient(stream_fn=stream_fn))

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "long story", "stream": True})
        assert parse_sse(r1.text) == [
            json.dumps({"text": "part "}),
            json.dumps({"text": "cut"}),
            "[DONE]",
        ]

        r2 = client.post("/ask", json={"question": "long story", "stream": True})
        assert parse_sse(r2.text) == [
            json.dumps({"text": "full answer"}),
            "[DONE]",
        ]
        assert attempt == 2


def test_second_model_answer_is_cached_even_while_first_is_down(tmp_path):
    calls: list[str] = []

    async def gen(model: str, contents: str):
        calls.append(model)
        if model == "model-first":
            raise RuntimeError("first model is down")
        return make_response(
            "backup answer",
            finish_reason="STOP",
            prompt_tokens=500,
            candidates_tokens=200,
        )

    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=FakeGenAIClient(generate_fn=gen))
    log_file = Path(settings.log_file)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "q1"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "backup answer"}
        assert calls == ["model-first", "model-second"]

        expected_cost = (500 * 10.0 + 200 * 20.0) / 1_000_000.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(
            expected_cost
        )

        # Ask again while first model is STILL down -> cache hit, 0 extra calls, 0 extra cost
        r2 = client.post("/ask", json={"question": "q1"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "backup answer"}
        assert calls == ["model-first", "model-second"]
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(
            expected_cost
        )

    lines = read_log_lines(log_file)
    assert len(lines) == 2
    assert lines[0]["cost_usd"] == pytest.approx(expected_cost)
    assert lines[1]["cost_usd"] == 0.0


def test_hedge_counts_cost_of_both_winner_and_loser(tmp_path):
    async def gen(model: str, contents: str):
        if model == "model-first":
            # Slower than hedge delay (0.15s) and slower than second model
            await asyncio.sleep(0.35)
            return make_response(
                "slow first",
                prompt_tokens=1000,
                candidates_tokens=1000,
            )
        # Second model starts at 0.15s and finishes quickly at ~0.18s
        await asyncio.sleep(0.03)
        return make_response(
            "fast second",
            prompt_tokens=200,
            candidates_tokens=100,
        )

    settings = make_settings(tmp_path, hedge_delay_seconds=0.15)
    app = create_app(settings=settings, client=FakeGenAIClient(generate_fn=gen))
    log_file = Path(settings.log_file)

    cost_first = (1000 * 1.0 + 1000 * 2.0) / 1_000_000.0
    cost_second = (200 * 10.0 + 100 * 20.0) / 1_000_000.0
    expected_total = cost_first + cost_second

    with TestClient(app) as client:
        t0 = time.monotonic()
        r = client.post("/ask", json={"question": "race"})
        elapsed = time.monotonic() - t0
        assert r.status_code == 200
        assert r.json() == {"answer": "fast second"}
        # Returned promptly without waiting for the slow first model
        assert elapsed < 0.30

        # Wait for the slow losing first model to finish in background
        time.sleep(0.30)
        stats = client.get("/stats").json()
        assert stats["total_cost_usd"] == pytest.approx(expected_total)

    lines = read_log_lines(log_file)
    assert len(lines) == 1
    assert lines[0]["cost_usd"] == pytest.approx(expected_total)


def test_hedge_first_wins_after_second_started_counts_both(tmp_path):
    async def gen(model: str, contents: str):
        if model == "model-first":
            # Finishes just after hedge delay (0.15s) -> at 0.20s
            await asyncio.sleep(0.20)
            return make_response(
                "first won",
                prompt_tokens=300,
                candidates_tokens=100,
            )
        # Second model starts at 0.15s and takes 0.25s -> finishes at 0.40s
        await asyncio.sleep(0.25)
        return make_response(
            "second lost",
            prompt_tokens=400,
            candidates_tokens=200,
        )

    settings = make_settings(tmp_path, hedge_delay_seconds=0.15)
    app = create_app(settings=settings, client=FakeGenAIClient(generate_fn=gen))
    log_file = Path(settings.log_file)

    cost_first = (300 * 1.0 + 100 * 2.0) / 1_000_000.0
    cost_second = (400 * 10.0 + 200 * 20.0) / 1_000_000.0

    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "race2"})
        assert r.status_code == 200
        assert r.json() == {"answer": "first won"}

    # Lifespan shutdown waits for background loser task to finish cleanly
    lines = read_log_lines(log_file)
    assert len(lines) == 1
    assert lines[0]["cost_usd"] == pytest.approx(cost_first + cost_second)


def test_streaming_hedge_counts_both_models(tmp_path):
    def stream_fn(model: str, contents: str):
        async def _iter():
            if model == "model-first":
                await asyncio.sleep(0.35)
                yield make_response(
                    "late first",
                    finish_reason="STOP",
                    prompt_tokens=1000,
                    candidates_tokens=500,
                )
            else:
                await asyncio.sleep(0.02)
                yield make_response("fast ", finish_reason=None, include_usage=False)
                yield make_response(
                    "second",
                    finish_reason="STOP",
                    prompt_tokens=100,
                    candidates_tokens=50,
                )

        return _iter()

    settings = make_settings(tmp_path, hedge_delay_seconds=0.15)
    app = create_app(settings=settings, client=FakeGenAIClient(stream_fn=stream_fn))
    log_file = Path(settings.log_file)

    cost_first = (1000 * 1.0 + 500 * 2.0) / 1_000_000.0
    cost_second = (100 * 10.0 + 50 * 20.0) / 1_000_000.0

    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "stream-race", "stream": True})
        assert r.status_code == 200
        assert parse_sse(r.text) == [
            json.dumps({"text": "fast "}),
            json.dumps({"text": "second"}),
            "[DONE]",
        ]
        time.sleep(0.30)
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(
            cost_first + cost_second
        )

    lines = read_log_lines(log_file)
    assert len(lines) == 1
    assert lines[0]["cost_usd"] == pytest.approx(cost_first + cost_second)


def test_two_concurrent_requests_on_just_expired_cache_both_get_answer(tmp_path):
    now = [100.0]
    call_count = 0

    async def gen(model: str, contents: str):
        nonlocal call_count
        call_count += 1
        await asyncio.sleep(0.02)
        return make_response(f"answer-{call_count}", prompt_tokens=100, candidates_tokens=50)

    settings = make_settings(tmp_path, cache_seconds=10.0)
    app = create_app(
        settings=settings,
        client=FakeGenAIClient(generate_fn=gen),
        clock=lambda: now[0],
    )

    async def run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # Populate cache at t=100
            r0 = await client.post("/ask", json={"question": "expiring"})
            assert r0.status_code == 200
            assert r0.json() == {"answer": "answer-1"}

            # Advance clock right to expiry (t=110.0)
            now[0] = 110.0

            # Fire 2 concurrent requests on the just-expired key
            r1, r2 = await asyncio.gather(
                client.post("/ask", json={"question": "expiring"}),
                client.post("/ask", json={"question": "expiring"}),
            )
            assert r1.status_code == 200
            assert r2.status_code == 200
            assert r1.json()["answer"].startswith("answer-")
            assert r2.json()["answer"].startswith("answer-")

    asyncio.run(run())


def test_caller_leaves_before_first_words_still_logs_and_counts_cost(tmp_path):
    def stream_fn(model: str, contents: str):
        async def _iter():
            # Delay before first words so client disconnects before any chunk
            await asyncio.sleep(0.20)
            yield make_response(
                "too late for caller",
                finish_reason="STOP",
                prompt_tokens=600,
                candidates_tokens=300,
            )

        return _iter()

    settings = make_settings(tmp_path, hedge_delay_seconds=2.0)
    app = create_app(settings=settings, client=FakeGenAIClient(stream_fn=stream_fn))
    log_file = Path(settings.log_file)
    expected_cost = (600 * 1.0 + 300 * 2.0) / 1_000_000.0

    with TestClient(app) as client:
        # Caller connects and immediately leaves before the first words arrive
        with client.stream("POST", "/ask", json={"question": "ghost", "stream": True}) as r:
            assert r.status_code == 200
        # Wait for the started model call to finish in background
        time.sleep(0.30)
        stats = client.get("/stats").json()
        assert stats["total_cost_usd"] == pytest.approx(expected_cost)

    lines = read_log_lines(log_file)
    assert len(lines) == 1
    assert lines[0]["cost_usd"] == pytest.approx(expected_cost)


def test_one_model_answers_and_other_blocks_prompt_keeps_paid_cost_in_total(tmp_path):
    # Case A: first model blocks prompt, second model answers
    async def gen_first_blocks(model: str, contents: str):
        if model == "model-first":
            return make_response(
                None,
                finish_reason=None,
                block_reason="SAFETY",
                prompt_tokens=50,
                candidates_tokens=0,
            )
        return make_response(
            "safe answer",
            finish_reason="STOP",
            prompt_tokens=200,
            candidates_tokens=100,
        )

    settings_a = make_settings(tmp_path / "a")
    app_a = create_app(
        settings=settings_a, client=FakeGenAIClient(generate_fn=gen_first_blocks)
    )
    cost_first_prompt = (50 * 1.0) / 1_000_000.0
    cost_second = (200 * 10.0 + 100 * 20.0) / 1_000_000.0

    with TestClient(app_a) as client:
        r = client.post("/ask", json={"question": "borderline"})
        assert r.status_code == 200
        assert r.json() == {"answer": "safe answer"}
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(
            cost_first_prompt + cost_second
        )

    lines_a = read_log_lines(Path(settings_a.log_file))
    assert len(lines_a) == 1
    assert lines_a[0]["cost_usd"] == pytest.approx(cost_first_prompt + cost_second)

    # Case B: first model is slow and blocks with no usage_metadata; second answers first
    async def gen_slow_first_blocks(model: str, contents: str):
        if model == "model-first":
            await asyncio.sleep(0.30)
            return make_response(
                None,
                finish_reason=None,
                block_reason="SAFETY",
                include_usage=False,
            )
        await asyncio.sleep(0.02)
        return make_response(
            "second answered",
            finish_reason="STOP",
            prompt_tokens=300,
            candidates_tokens=150,
        )

    settings_b = make_settings(tmp_path / "b", hedge_delay_seconds=0.10)
    app_b = create_app(
        settings=settings_b, client=FakeGenAIClient(generate_fn=gen_slow_first_blocks)
    )
    expected_b = (300 * 10.0 + 150 * 20.0) / 1_000_000.0

    with TestClient(app_b) as client:
        r = client.post("/ask", json={"question": "borderline2"})
        assert r.status_code == 200
        assert r.json() == {"answer": "second answered"}
        time.sleep(0.30)
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(
            expected_b
        )

    lines_b = read_log_lines(Path(settings_b.log_file))
    assert len(lines_b) == 1
    assert lines_b[0]["cost_usd"] == pytest.approx(expected_b)


def test_real_google_genai_sdk_with_mock_transport(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", "http://fake-gemini.local")

    async def handler(request: httpx.Request) -> httpx.Response:
        if "streamGenerateContent" in str(request.url):
            body = (
                "data: "
                + json.dumps(
                    {
                        "candidates": [
                            {"content": {"parts": [{"text": "One "}], "role": "model"}}
                        ]
                    }
                )
                + "\n\n"
                + "data: "
                + json.dumps(
                    {
                        "candidates": [
                            {
                                "content": {
                                    "parts": [{"text": "Two"}],
                                    "role": "model",
                                },
                                "finishReason": "STOP",
                            }
                        ],
                        "usageMetadata": {
                            "promptTokenCount": 400,
                            "candidatesTokenCount": 200,
                        },
                    }
                )
                + "\n\n"
            )
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                content=body.encode("utf-8"),
            )
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {"parts": [{"text": "42"}], "role": "model"},
                        "finishReason": "STOP",
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 500,
                    "candidatesTokenCount": 250,
                },
            },
        )

    async_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    real_client = genai.Client(
        http_options=types.HttpOptions(httpx_async_client=async_http)
    )

    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=real_client)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "meaning"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "42"}

        r2 = client.post("/ask", json={"question": "count", "stream": True})
        assert r2.status_code == 200
        assert parse_sse(r2.text) == [
            json.dumps({"text": "One "}),
            json.dumps({"text": "Two"}),
            "[DONE]",
        ]

        cost1 = (500 * 1.0 + 250 * 2.0) / 1_000_000.0
        cost2 = (400 * 1.0 + 200 * 2.0) / 1_000_000.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(
            cost1 + cost2
        )

    lines = read_log_lines(Path(settings.log_file))
    assert len(lines) == 2


def test_non_streaming_caller_disconnect_still_logs_and_counts_cost(tmp_path):
    async def gen(model: str, contents: str):
        await asyncio.sleep(0.20)
        return make_response(
            "done after disconnect",
            finish_reason="STOP",
            prompt_tokens=400,
            candidates_tokens=100,
        )

    settings = make_settings(tmp_path, hedge_delay_seconds=2.0)
    app = create_app(settings=settings, client=FakeGenAIClient(generate_fn=gen))
    expected_cost = (400 * 1.0 + 100 * 2.0) / 1_000_000.0

    async def run():
        svc = app.state.get_service()
        req_task = asyncio.create_task(svc.ask("bye"))
        await asyncio.sleep(0.03)
        req_task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await req_task
        await svc.shutdown()
        assert svc.costs.total_cost_usd == pytest.approx(expected_cost)

    asyncio.run(run())
    lines = read_log_lines(Path(settings.log_file))
    assert len(lines) == 1
    assert lines[0]["cost_usd"] == pytest.approx(expected_cost)


def test_streaming_first_blocks_second_answers_and_both_fail_logs(tmp_path):
    def stream_fn(model: str, contents: str):
        async def _iter():
            if model == "model-first":
                yield make_response(
                    None,
                    finish_reason=None,
                    block_reason="SAFETY",
                    include_usage=False,
                )
            else:
                yield make_response(
                    "fallback stream",
                    finish_reason="STOP",
                    prompt_tokens=100,
                    candidates_tokens=50,
                )

        return _iter()

    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=FakeGenAIClient(stream_fn=stream_fn))
    expected_cost = (100 * 10.0 + 50 * 20.0) / 1_000_000.0

    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "blocked-stream", "stream": True})
        assert r.status_code == 200
        assert parse_sse(r.text) == [
            json.dumps({"text": "fallback stream"}),
            "[DONE]",
        ]
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(
            expected_cost
        )

    lines = read_log_lines(Path(settings.log_file))
    assert len(lines) == 1
    assert lines[0]["cost_usd"] == pytest.approx(expected_cost)


def test_both_models_fail_returns_502_and_logs(tmp_path):
    async def gen(model: str, contents: str):
        raise RuntimeError(f"{model} failed")

    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=FakeGenAIClient(generate_fn=gen))

    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "boom"})
        assert r.status_code == 502

    lines = read_log_lines(Path(settings.log_file))
    assert len(lines) == 1
    assert lines[0]["cost_usd"] == 0.0
    assert lines[0]["status"] == "error"

