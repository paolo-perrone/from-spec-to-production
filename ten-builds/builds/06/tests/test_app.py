from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from google.genai import types

from app import Settings, create_app


def make_response(
    text: str | None = None,
    in_tokens: int = 0,
    out_tokens: int = 0,
    finish_reason: types.FinishReason | None = types.FinishReason.STOP,
    block_reason: types.BlockedReason | None = None,
) -> types.GenerateContentResponse:
    candidates = []
    if text is not None:
        candidates.append(
            types.Candidate(
                content=types.Content(
                    role="model",
                    parts=[types.Part(text=text)],
                ),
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
    )
    return types.GenerateContentResponse(
        candidates=candidates,
        prompt_feedback=prompt_feedback,
        usage_metadata=usage,
    )


class FakeAsyncModels:
    def __init__(self, generate_fn: Any = None, stream_fn: Any = None) -> None:
        self._generate_fn = generate_fn
        self._stream_fn = stream_fn
        self.generate_calls: list[dict[str, Any]] = []
        self.stream_calls: list[dict[str, Any]] = []

    async def generate_content(self, *, model: str, contents: Any, config: Any = None) -> Any:
        self.generate_calls.append({"model": model, "contents": contents})
        return await self._generate_fn(model, contents)

    async def generate_content_stream(self, *, model: str, contents: Any, config: Any = None) -> Any:
        self.stream_calls.append({"model": model, "contents": contents})
        return self._stream_fn(model, contents)


class FakeAio:
    def __init__(self, models: FakeAsyncModels) -> None:
        self.models = models


class FakeClient:
    def __init__(self, generate_fn: Any = None, stream_fn: Any = None) -> None:
        self.models_impl = FakeAsyncModels(generate_fn=generate_fn, stream_fn=stream_fn)
        self.aio = FakeAio(self.models_impl)


def _set_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, **overrides: str) -> Path:
    log_file = tmp_path / "requests.jsonl"
    env = {
        "FIRST_MODEL": "gemini-first",
        "SECOND_MODEL": "gemini-second",
        "FIRST_PRICE_IN": "1.0",
        "FIRST_PRICE_OUT": "2.0",
        "SECOND_PRICE_IN": "10.0",
        "SECOND_PRICE_OUT": "20.0",
        "CACHE_SECONDS": "3600",
        "LOG_FILE": str(log_file),
    }
    env.update(overrides)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    return log_file


def _read_logs(log_file: Path) -> list[dict[str, Any]]:
    if not log_file.exists():
        return []
    return [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_settings_default_cache_seconds(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CACHE_SECONDS", raising=False)
    s = Settings.from_env()
    assert s.cache_seconds == 3600.0


def test_non_streaming_ask_and_cost_and_cache(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    log_file = _set_env(monkeypatch, tmp_path)

    async def gen(model: str, contents: str) -> types.GenerateContentResponse:
        return make_response("42", in_tokens=100_000, out_tokens=50_000)

    fake_client = FakeClient(generate_fn=gen)
    app = create_app(client=fake_client)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "What is the answer?"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "42"}

        # Expected cost: (100_000 * 1.0 + 50_000 * 2.0) / 1_000_000 = 0.20
        stats = client.get("/stats").json()
        assert stats["total_cost_usd"] == pytest.approx(0.20)

        # Second request hits cache: no new model call, cost 0
        r2 = client.post("/ask", json={"question": "What is the answer?"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "42"}
        assert len(fake_client.models_impl.generate_calls) == 1
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.20)

    logs = _read_logs(log_file)
    assert len(logs) == 2
    assert logs[0]["cost_usd"] == pytest.approx(0.20)
    assert logs[1]["cost_usd"] == pytest.approx(0.0)


def test_streaming_ask_sse_and_cache(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    log_file = _set_env(monkeypatch, tmp_path)

    async def stream_gen(model: str, contents: str):
        yield make_response("Hello ", in_tokens=100_000, out_tokens=10_000, finish_reason=None)
        yield make_response("world!", in_tokens=100_000, out_tokens=50_000, finish_reason=types.FinishReason.STOP)

    fake_client = FakeClient(stream_fn=stream_gen)
    app = create_app(client=fake_client)

    with TestClient(app) as client:
        with client.stream("POST", "/ask", json={"question": "Hi", "stream": True}) as resp:
            assert resp.status_code == 200
            lines = [line for line in resp.iter_lines() if line]

        assert lines == [
            'data: {"text": "Hello "}',
            'data: {"text": "world!"}',
            "data: [DONE]",
        ]
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.20)

        # Non-streaming request for same question hits cache
        r2 = client.post("/ask", json={"question": "Hi"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "Hello world!"}
        assert len(fake_client.models_impl.stream_calls) == 1
        assert len(fake_client.models_impl.generate_calls) == 0

    logs = _read_logs(log_file)
    assert len(logs) == 2
    assert logs[0]["cost_usd"] == pytest.approx(0.20)
    assert logs[1]["cost_usd"] == pytest.approx(0.0)


def test_never_cache_cutoff_answer_non_streaming(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _set_env(monkeypatch, tmp_path)
    calls = 0

    async def gen(model: str, contents: str) -> types.GenerateContentResponse:
        nonlocal calls
        calls += 1
        if calls == 1:
            return make_response("partial...", in_tokens=1000, out_tokens=1000, finish_reason=types.FinishReason.MAX_TOKENS)
        return make_response("complete!", in_tokens=1000, out_tokens=1000, finish_reason=types.FinishReason.STOP)

    fake_client = FakeClient(generate_fn=gen)
    app = create_app(client=fake_client)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "Tell me a story"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "partial..."}

        r2 = client.post("/ask", json={"question": "Tell me a story"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "complete!"}
        assert calls == 2


def test_never_cache_cutoff_answer_streaming(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _set_env(monkeypatch, tmp_path)
    calls = 0

    async def stream_gen(model: str, contents: str):
        nonlocal calls
        calls += 1
        if calls == 1:
            yield make_response("part 1 ", in_tokens=1000, out_tokens=500, finish_reason=None)
            yield make_response("cut", in_tokens=1000, out_tokens=1000, finish_reason=types.FinishReason.MAX_TOKENS)
        else:
            yield make_response("fresh complete", in_tokens=1000, out_tokens=1000, finish_reason=types.FinishReason.STOP)

    async def gen(model: str, contents: str) -> types.GenerateContentResponse:
        nonlocal calls
        calls += 1
        return make_response("fresh complete", in_tokens=1000, out_tokens=1000, finish_reason=types.FinishReason.STOP)

    fake_client = FakeClient(generate_fn=gen, stream_fn=stream_gen)
    app = create_app(client=fake_client)

    with TestClient(app) as client:
        with client.stream("POST", "/ask", json={"question": "Stream story", "stream": True}) as resp:
            _ = list(resp.iter_lines())

        r2 = client.post("/ask", json={"question": "Stream story"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "fresh complete"}
        assert calls == 2


def test_second_model_answers_when_first_down_and_caches(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    log_file = _set_env(monkeypatch, tmp_path)

    async def gen(model: str, contents: str) -> types.GenerateContentResponse:
        if model == "gemini-first":
            raise RuntimeError("First model is down")
        return make_response("from second", in_tokens=100_000, out_tokens=50_000)

    fake_client = FakeClient(generate_fn=gen)
    app = create_app(client=fake_client)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "Help?"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "from second"}
        # Second model cost: (100_000 * 10 + 50_000 * 20) / 1_000_000 = 2.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(2.0)

        # Asking again hits cache even while first model is still down
        r2 = client.post("/ask", json={"question": "Help?"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "from second"}
        assert len(fake_client.models_impl.generate_calls) == 2  # 1st + 2nd on first request only
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(2.0)

    logs = _read_logs(log_file)
    assert len(logs) == 2
    assert logs[0]["cost_usd"] == pytest.approx(2.0)
    assert logs[1]["cost_usd"] == pytest.approx(0.0)


def test_hedging_slow_first_model_counts_both_costs(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _set_env(monkeypatch, tmp_path)
    first_started = asyncio.Event()
    first_finished = asyncio.Event()

    async def gen(model: str, contents: str) -> types.GenerateContentResponse:
        if model == "gemini-first":
            first_started.set()
            await asyncio.sleep(0.25)
            first_finished.set()
            return make_response("slow first", in_tokens=100_000, out_tokens=50_000)
        return make_response("fast second", in_tokens=100_000, out_tokens=50_000)

    fake_client = FakeClient(generate_fn=gen)
    app = create_app(client=fake_client, hedge_delay=0.05)

    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "Race?"})
        assert r.status_code == 200
        assert r.json() == {"answer": "fast second"}
        assert first_started.is_set()

    # After TestClient exits lifespan, background first model task has finished and its cost is counted too
    assert first_finished.is_set()
    assert app.state.service.total_cost_usd == pytest.approx(2.0 + 0.20)


def test_default_two_second_hedge_delay(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _set_env(monkeypatch, tmp_path)

    async def gen(model: str, contents: str) -> types.GenerateContentResponse:
        if model == "gemini-first":
            await asyncio.sleep(3.0)
            return make_response("slow first", in_tokens=1000, out_tokens=1000)
        return make_response("second after 2s", in_tokens=1000, out_tokens=1000)

    fake_client = FakeClient(generate_fn=gen)
    app = create_app(client=fake_client)  # default hedge_delay=2.0

    t0 = time.monotonic()
    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "Wait 2s"})
        elapsed = time.monotonic() - t0
        assert r.status_code == 200
        assert r.json() == {"answer": "second after 2s"}
        assert elapsed >= 1.9
        assert elapsed < 2.9


def test_two_requests_meet_on_just_expired_cache(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _set_env(monkeypatch, tmp_path, CACHE_SECONDS="0.05")
    call_count = 0

    async def gen(model: str, contents: str) -> types.GenerateContentResponse:
        nonlocal call_count
        call_count += 1
        await asyncio.sleep(0.02)
        return make_response(f"ans-{call_count}", in_tokens=1000, out_tokens=1000)

    fake_client = FakeClient(generate_fn=gen)
    app = create_app(client=fake_client)

    async def run_concurrent() -> tuple[httpx.Response, httpx.Response]:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            r0 = await ac.post("/ask", json={"question": "expiring"})
            assert r0.status_code == 200
            await asyncio.sleep(0.06)  # let cache expire
            r1, r2 = await asyncio.gather(
                ac.post("/ask", json={"question": "expiring"}),
                ac.post("/ask", json={"question": "expiring"}),
            )
            return r1, r2

    r1, r2 = asyncio.run(run_concurrent())
    assert r1.status_code == 200
    assert r2.status_code == 200
    assert "answer" in r1.json()
    assert "answer" in r2.json()


def test_caller_leaves_before_first_words_logs_and_counts_cost(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    log_file = _set_env(monkeypatch, tmp_path)

    async def stream_gen(model: str, contents: str):
        await asyncio.sleep(0.05)
        yield make_response("delayed first words", in_tokens=100_000, out_tokens=50_000, finish_reason=types.FinishReason.STOP)

    fake_client = FakeClient(stream_fn=stream_gen)
    app = create_app(client=fake_client)

    async def run_and_disconnect() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            async with ac.stream("POST", "/ask", json={"question": "leave early", "stream": True}) as resp:
                assert resp.status_code == 200
                # Leave immediately before reading any chunks
                return

    async def scenario() -> None:
        await run_and_disconnect()
        # Allow background stream task and finalizer to finish
        if app.state.service.background_tasks:
            await asyncio.gather(*list(app.state.service.background_tasks), return_exceptions=True)

    asyncio.run(scenario())

    assert app.state.service.total_cost_usd == pytest.approx(0.20)
    logs = _read_logs(log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(0.20)


def test_one_model_answers_other_blocks_prompt_cost_still_counted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    log_file = _set_env(monkeypatch, tmp_path)

    async def gen(model: str, contents: str) -> types.GenerateContentResponse:
        if model == "gemini-first":
            return make_response(
                text=None,
                in_tokens=100_000,
                out_tokens=0,
                block_reason=types.BlockedReason.SAFETY,
            )
        return make_response("safe answer", in_tokens=100_000, out_tokens=50_000)

    fake_client = FakeClient(generate_fn=gen)
    app = create_app(client=fake_client)

    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "borderline"})
        assert r.status_code == 200
        assert r.json() == {"answer": "safe answer"}
        # First model prompt cost: 0.10, second model cost: 2.00 -> total 2.10
        stats = client.get("/stats").json()
        assert stats["total_cost_usd"] == pytest.approx(2.10)

    logs = _read_logs(log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(2.10)


def test_streaming_hedging_slow_first_model_second_wins(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _set_env(monkeypatch, tmp_path)

    async def stream_gen(model: str, contents: str):
        if model == "gemini-first":
            await asyncio.sleep(0.25)
            yield make_response("slow first", in_tokens=100_000, out_tokens=50_000, finish_reason=types.FinishReason.STOP)
        else:
            yield make_response("fast ", in_tokens=100_000, out_tokens=10_000, finish_reason=None)
            yield make_response("second", in_tokens=100_000, out_tokens=50_000, finish_reason=types.FinishReason.STOP)

    fake_client = FakeClient(stream_fn=stream_gen)
    app = create_app(client=fake_client, hedge_delay=0.05)

    with TestClient(app) as client:
        with client.stream("POST", "/ask", json={"question": "Stream race?", "stream": True}) as resp:
            assert resp.status_code == 200
            lines = [line for line in resp.iter_lines() if line]

        assert lines == [
            'data: {"text": "fast "}',
            'data: {"text": "second"}',
            "data: [DONE]",
        ]

    # Both models' costs are counted
    assert app.state.service.total_cost_usd == pytest.approx(2.0 + 0.20)


def test_start_sh_exists_and_executable() -> None:
    start_sh = Path(__file__).resolve().parent.parent / "start.sh"
    assert start_sh.exists()
    content = start_sh.read_text(encoding="utf-8")
    assert "127.0.0.1" in content
    assert "PORT" in content
    assert "uvicorn" in content
    assert start_sh.stat().st_mode & 0o111
