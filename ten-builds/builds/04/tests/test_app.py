from __future__ import annotations

import asyncio
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from google.genai import types

from app import create_app


def make_response(
    text: str | None,
    *,
    prompt_tokens: int = 0,
    output_tokens: int = 0,
    finish_reason: types.FinishReason | None = types.FinishReason.STOP,
    block_reason: types.BlockedReason | None = None,
) -> types.GenerateContentResponse:
    candidates = None
    if block_reason is None:
        parts = [types.Part(text=text)] if text is not None else []
        candidates = [
            types.Candidate(
                content=types.Content(parts=parts),
                finish_reason=finish_reason,
            )
        ]
    prompt_feedback = (
        types.GenerateContentResponsePromptFeedback(block_reason=block_reason)
        if block_reason is not None
        else None
    )
    usage = types.GenerateContentResponseUsageMetadata(
        prompt_token_count=prompt_tokens,
        candidates_token_count=output_tokens,
    )
    return types.GenerateContentResponse(
        candidates=candidates,
        prompt_feedback=prompt_feedback,
        usage_metadata=usage,
    )


class FakeAsyncModels:
    def __init__(self, generate_fn=None, stream_fn=None):
        self._generate_fn = generate_fn
        self._stream_fn = stream_fn
        self.calls: list[tuple[str, str]] = []

    async def generate_content(self, *, model: str, contents: Any, config: Any = None):
        self.calls.append((model, str(contents)))
        return await self._generate_fn(model, contents)

    async def generate_content_stream(self, *, model: str, contents: Any, config: Any = None):
        self.calls.append((model, str(contents)))
        return self._stream_fn(model, contents)


class FakeAio:
    def __init__(self, models: FakeAsyncModels):
        self.models = models


class FakeClient:
    def __init__(self, generate_fn=None, stream_fn=None):
        self.aio = FakeAio(FakeAsyncModels(generate_fn=generate_fn, stream_fn=stream_fn))


@pytest.fixture
def env_setup(monkeypatch, tmp_path: Path):
    log_file = tmp_path / "requests.jsonl"
    monkeypatch.setenv("FIRST_MODEL", "model-one")
    monkeypatch.setenv("SECOND_MODEL", "model-two")
    monkeypatch.setenv("FIRST_PRICE_IN", "1.0")
    monkeypatch.setenv("FIRST_PRICE_OUT", "2.0")
    monkeypatch.setenv("SECOND_PRICE_IN", "10.0")
    monkeypatch.setenv("SECOND_PRICE_OUT", "20.0")
    monkeypatch.setenv("CACHE_SECONDS", "3600")
    monkeypatch.setenv("LOG_FILE", str(log_file))
    return log_file


def read_logs(log_file: Path) -> list[dict[str, Any]]:
    if not log_file.exists():
        return []
    return [json.loads(line) for line in log_file.read_text().splitlines() if line.strip()]


def test_basic_ask_stats_and_logging(env_setup: Path):
    async def gen(model, contents):
        return make_response("42", prompt_tokens=1_000_000, output_tokens=500_000)

    client_mock = FakeClient(generate_fn=gen)
    app = create_app(genai_client=client_mock)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "What is the answer?"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "42"}

        # Expected cost: 1M * $1 + 0.5M * $2 = $2.0
        stats = client.get("/stats")
        assert stats.status_code == 200
        assert stats.json()["total_cost_usd"] == pytest.approx(2.0)

        # Second call hits cache -> no new model call, cost stays $2.0
        resp2 = client.post("/ask", json={"question": "What is the answer?"})
        assert resp2.status_code == 200
        assert resp2.json() == {"answer": "42"}
        assert len(client_mock.aio.models.calls) == 1
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(2.0)

    logs = read_logs(env_setup)
    assert len(logs) == 2
    assert logs[0]["cost_usd"] == pytest.approx(2.0)
    assert logs[1]["cost_usd"] == pytest.approx(0.0)


def test_streaming_sse_format_and_cache(env_setup: Path):
    async def stream_gen(model, contents):
        yield make_response("Hello ", prompt_tokens=500_000, output_tokens=100_000, finish_reason=None)
        yield make_response("world", prompt_tokens=500_000, output_tokens=250_000, finish_reason=types.FinishReason.STOP)

    client_mock = FakeClient(stream_fn=lambda m, c: stream_gen(m, c))
    app = create_app(genai_client=client_mock)

    with TestClient(app) as client:
        with client.stream("POST", "/ask", json={"question": "greet", "stream": True}) as resp:
            assert resp.status_code == 200
            lines = [line for line in resp.iter_lines() if line]

        assert lines == [
            'data: {"text": "Hello "}',
            'data: {"text": "world"}',
            "data: [DONE]",
        ]
        # Cost: 0.5M * $1 + 0.25M * $2 = $1.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(1.0)

        # Cached stream hit
        with client.stream("POST", "/ask", json={"question": "greet", "stream": True}) as resp2:
            lines2 = [line for line in resp2.iter_lines() if line]
        assert lines2 == [
            'data: {"text": "Hello world"}',
            "data: [DONE]",
        ]
        assert len(client_mock.aio.models.calls) == 1


def test_hedge_slow_first_model_counts_both_costs(env_setup: Path):
    first_finished = False

    async def gen(model, contents):
        nonlocal first_finished
        if model == "model-one":
            await asyncio.sleep(0.15)
            first_finished = True
            return make_response("from-one", prompt_tokens=1_000_000, output_tokens=0)
        else:
            await asyncio.sleep(0.02)
            return make_response("from-two", prompt_tokens=1_000_000, output_tokens=0)

    client_mock = FakeClient(generate_fn=gen)
    app = create_app(genai_client=client_mock, hedge_delay=0.05)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "slow question"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "from-two"}

    # After lifespan exits, background model-one task has also completed
    assert first_finished is True
    # model-one: $1.0, model-two: $10.0 -> total $11.0
    assert app.state.total_cost_usd == pytest.approx(11.0)
    logs = read_logs(env_setup)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(11.0)


def test_second_model_answer_is_cached_while_first_is_down(env_setup: Path):
    async def gen(model, contents):
        if model == "model-one":
            raise RuntimeError("model-one is down")
        return make_response("fallback-answer", prompt_tokens=100_000, output_tokens=0)

    client_mock = FakeClient(generate_fn=gen)
    app = create_app(genai_client=client_mock)

    with TestClient(app) as client:
        resp1 = client.post("/ask", json={"question": "resilient?"})
        assert resp1.status_code == 200
        assert resp1.json() == {"answer": "fallback-answer"}
        assert len(client_mock.aio.models.calls) == 2

        # Ask again while model-one is still down -> served from cache without calling either model
        resp2 = client.post("/ask", json={"question": "resilient?"})
        assert resp2.status_code == 200
        assert resp2.json() == {"answer": "fallback-answer"}
        assert len(client_mock.aio.models.calls) == 2
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(1.0)


def test_never_cache_cutoff_answer_non_stream_and_stream(env_setup: Path):
    call_num = 0

    async def gen(model, contents):
        nonlocal call_num
        call_num += 1
        if call_num == 1:
            return make_response(
                "truncated...",
                prompt_tokens=100_000,
                output_tokens=0,
                finish_reason=types.FinishReason.MAX_TOKENS,
            )
        return make_response("complete answer", prompt_tokens=100_000, output_tokens=0)

    client_mock = FakeClient(generate_fn=gen)
    app = create_app(genai_client=client_mock)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "long q"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "truncated..."}

        r2 = client.post("/ask", json={"question": "long q"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "complete answer"}
        assert call_num == 2

    # Also test streaming MAX_TOKENS
    stream_num = 0

    async def sgen(model, contents):
        nonlocal stream_num
        stream_num += 1
        if stream_num == 1:
            yield make_response("part1", prompt_tokens=100_000, output_tokens=0, finish_reason=types.FinishReason.MAX_TOKENS)
        else:
            yield make_response("full", prompt_tokens=100_000, output_tokens=0, finish_reason=types.FinishReason.STOP)

    client_mock2 = FakeClient(stream_fn=lambda m, c: sgen(m, c))
    app2 = create_app(genai_client=client_mock2)

    with TestClient(app2) as client2:
        with client2.stream("POST", "/ask", json={"question": "long sq", "stream": True}) as s1:
            lines1 = [l for l in s1.iter_lines() if l]
        assert lines1 == ['data: {"text": "part1"}', "data: [DONE]"]

        with client2.stream("POST", "/ask", json={"question": "long sq", "stream": True}) as s2:
            lines2 = [l for l in s2.iter_lines() if l]
        assert lines2 == ['data: {"text": "full"}', "data: [DONE]"]
        assert stream_num == 2


def test_concurrent_requests_on_just_expired_cache(env_setup: Path, monkeypatch):
    monkeypatch.setenv("CACHE_SECONDS", "0.05")
    counter = 0

    async def gen(model, contents):
        nonlocal counter
        counter += 1
        await asyncio.sleep(0.02)
        return make_response(f"ans-{counter}", prompt_tokens=100_000, output_tokens=0)

    client_mock = FakeClient(generate_fn=gen)
    app = create_app(genai_client=client_mock)

    with TestClient(app) as client:
        r0 = client.post("/ask", json={"question": "expiring"})
        assert r0.status_code == 200

        # Wait for cache entry to expire
        time.sleep(0.07)

        def do_req():
            return client.post("/ask", json={"question": "expiring"})

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(do_req)
            f2 = pool.submit(do_req)
            res1 = f1.result()
            res2 = f2.result()

        assert res1.status_code == 200
        assert res2.status_code == 200
        assert "answer" in res1.json()
        assert "answer" in res2.json()


def test_caller_leaves_before_first_words_logs_cost(env_setup: Path):
    async def sgen(model, contents):
        await asyncio.sleep(0.08)
        yield make_response("delayed hello", prompt_tokens=1_000_000, output_tokens=500_000)

    client_mock = FakeClient(stream_fn=lambda m, c: sgen(m, c))
    app = create_app(genai_client=client_mock)

    with TestClient(app) as client:
        with client.stream("POST", "/ask", json={"question": "disconnect early", "stream": True}) as resp:
            assert resp.status_code == 200
            # Close immediately without reading any chunks (before first words)

    # Lifespan exit awaits background tasks
    assert app.state.total_cost_usd == pytest.approx(2.0)
    logs = read_logs(env_setup)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(2.0)


def test_one_answers_other_blocks_prompt_keeps_paid_cost(env_setup: Path):
    async def gen(model, contents):
        if model == "model-one":
            await asyncio.sleep(0.1)
            return make_response(
                None,
                prompt_tokens=500_000,
                output_tokens=0,
                block_reason=types.BlockedReason.SAFETY,
            )
        else:
            await asyncio.sleep(0.02)
            return make_response("safe answer", prompt_tokens=1_000_000, output_tokens=0)

    client_mock = FakeClient(generate_fn=gen)
    app = create_app(genai_client=client_mock, hedge_delay=0.04)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "edgy prompt"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "safe answer"}

    # model-one: 0.5M * $1 = $0.50; model-two: 1M * $10 = $10.00 -> $10.50
    assert app.state.total_cost_usd == pytest.approx(10.5)
    logs = read_logs(env_setup)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(10.5)


def test_default_2s_hedge_delay(env_setup: Path):
    app = create_app()
    assert app.state.hedge_delay == 2.0


def test_stream_hedge_slow_first_model_counts_both_costs(env_setup: Path):
    first_finished = False

    async def sgen(model, contents):
        nonlocal first_finished
        if model == "model-one":
            await asyncio.sleep(0.12)
            yield make_response("slow-1", prompt_tokens=1_000_000, output_tokens=0, finish_reason=types.FinishReason.STOP)
            first_finished = True
        else:
            await asyncio.sleep(0.01)
            yield make_response("fast-2", prompt_tokens=1_000_000, output_tokens=0, finish_reason=types.FinishReason.STOP)

    client_mock = FakeClient(stream_fn=lambda m, c: sgen(m, c))
    app = create_app(genai_client=client_mock, hedge_delay=0.04)

    with TestClient(app) as client:
        with client.stream("POST", "/ask", json={"question": "stream hedge", "stream": True}) as resp:
            lines = [l for l in resp.iter_lines() if l]
        assert lines == ['data: {"text": "fast-2"}', "data: [DONE]"]

    assert first_finished is True
    assert app.state.total_cost_usd == pytest.approx(11.0)
    logs = read_logs(env_setup)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(11.0)


def test_hedge_first_still_wins_after_second_started(env_setup: Path):
    async def gen(model, contents):
        if model == "model-one":
            await asyncio.sleep(0.06)
            return make_response("first-won", prompt_tokens=1_000_000, output_tokens=0)
        else:
            await asyncio.sleep(0.12)
            return make_response("second-lost", prompt_tokens=1_000_000, output_tokens=0)

    client_mock = FakeClient(generate_fn=gen)
    app = create_app(genai_client=client_mock, hedge_delay=0.03)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "race"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "first-won"}

    assert app.state.total_cost_usd == pytest.approx(11.0)


def test_both_models_fail_returns_502_and_logs(env_setup: Path):
    async def gen(model, contents):
        if model == "model-one":
            return make_response(
                None,
                prompt_tokens=500_000,
                output_tokens=0,
                block_reason=types.BlockedReason.SAFETY,
            )
        raise RuntimeError("model-two down")

    client_mock = FakeClient(generate_fn=gen)
    app = create_app(genai_client=client_mock)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "bad"})
        assert resp.status_code == 502

    assert app.state.total_cost_usd == pytest.approx(0.5)
    logs = read_logs(env_setup)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(0.5)
    assert logs[0]["status"] == "error"
