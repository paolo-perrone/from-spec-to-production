from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
import json
from pathlib import Path
import time
from typing import Any

from fastapi.testclient import TestClient
from google import genai
from google.genai import types
import httpx
import pytest

from app import DEFAULT_CACHE_SECONDS, DEFAULT_HEDGE_DELAY_SECONDS, ModelSpec, Settings, create_app


def make_response(
    text: str | None,
    prompt_tokens: int | None = None,
    candidates_tokens: int | None = None,
    thoughts_tokens: int | None = None,
) -> types.GenerateContentResponse:
    candidates = (
        [types.Candidate(content=types.Content(parts=[types.Part(text=text)]))]
        if text is not None
        else []
    )
    usage = None
    if any(v is not None for v in (prompt_tokens, candidates_tokens, thoughts_tokens)):
        usage = types.GenerateContentResponseUsageMetadata(
            prompt_token_count=prompt_tokens,
            candidates_token_count=candidates_tokens,
            thoughts_token_count=thoughts_tokens,
        )
    return types.GenerateContentResponse(candidates=candidates, usage_metadata=usage)


class FakeAsyncModels:
    def __init__(
        self,
        generate_handler: Callable[[str, Any], Any] | None = None,
        stream_handler: Callable[[str, Any], Any] | None = None,
    ) -> None:
        self.generate_calls: list[tuple[str, Any]] = []
        self.stream_calls: list[tuple[str, Any]] = []
        self._generate_handler = generate_handler
        self._stream_handler = stream_handler

    async def generate_content(self, *, model: str, contents: Any, config: Any = None) -> Any:
        self.generate_calls.append((model, contents))
        if self._generate_handler is None:
            raise NotImplementedError("generate_handler not configured")
        result = self._generate_handler(model, contents)
        if asyncio.iscoroutine(result):
            return await result
        return result

    async def generate_content_stream(
        self, *, model: str, contents: Any, config: Any = None
    ) -> AsyncIterator[Any]:
        self.stream_calls.append((model, contents))
        if self._stream_handler is None:
            raise NotImplementedError("stream_handler not configured")
        result = self._stream_handler(model, contents)
        if asyncio.iscoroutine(result):
            return await result
        return result


class FakeGenAIClient:
    def __init__(
        self,
        generate_handler: Callable[[str, Any], Any] | None = None,
        stream_handler: Callable[[str, Any], Any] | None = None,
    ) -> None:
        self.models_api = FakeAsyncModels(generate_handler, stream_handler)
        self.aio = type("Aio", (), {"models": self.models_api})()


def make_settings(
    tmp_path: Path,
    *,
    cache_seconds: float = 3600.0,
    hedge_delay_seconds: float = 0.08,
) -> Settings:
    return Settings(
        first_model=ModelSpec("gemini-fast", price_in_per_million=1.0, price_out_per_million=2.0),
        second_model=ModelSpec("gemini-backup", price_in_per_million=3.0, price_out_per_million=6.0),
        cache_seconds=cache_seconds,
        log_file=str(tmp_path / "requests.jsonl"),
        hedge_delay_seconds=hedge_delay_seconds,
    )


def read_log_lines(log_file: str) -> list[dict[str, Any]]:
    path = Path(log_file)
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def parse_sse(raw_text: str) -> list[str]:
    events: list[str] = []
    for block in raw_text.strip().split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data: "):
                events.append(line[len("data: ") :])
    return events


def test_ask_non_streaming_uses_first_model_and_logs_cost(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)

    async def gen(model: str, contents: str) -> types.GenerateContentResponse:
        return make_response(f"{model}: 4", prompt_tokens=1000, candidates_tokens=500)

    fake = FakeGenAIClient(generate_handler=gen)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as client:
        assert client.get("/stats").json() == {"total_cost_usd": 0.0}

        resp = client.post("/ask", json={"question": "What is 2+2?"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "gemini-fast: 4"}

        # Expected cost: (1000 * 1.0 + 500 * 2.0) / 1_000_000 = 0.002
        expected_cost = 0.002
        stats = client.get("/stats").json()
        assert stats["total_cost_usd"] == pytest.approx(expected_cost)

    assert fake.models_api.generate_calls == [("gemini-fast", "What is 2+2?")]
    logs = read_log_lines(settings.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(expected_cost)
    assert logs[0]["model"] == "gemini-fast"
    assert logs[0]["cached"] is False
    assert logs[0]["stream"] is False


def test_ask_streaming_sse_and_cost_with_thoughts_tokens(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)

    async def stream_gen(model: str, contents: str) -> AsyncIterator[types.GenerateContentResponse]:
        async def _iter() -> AsyncIterator[types.GenerateContentResponse]:
            yield make_response("Hello ")
            await asyncio.sleep(0.01)
            yield make_response("world!")
            yield make_response(None, prompt_tokens=2000, candidates_tokens=300, thoughts_tokens=200)

        return _iter()

    fake = FakeGenAIClient(stream_handler=stream_gen)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as client:
        with client.stream("POST", "/ask", json={"question": "Greet me", "stream": True}) as resp:
            assert resp.status_code == 200
            assert resp.headers["content-type"].startswith("text/event-stream")
            body = "".join(resp.iter_text())

        events = parse_sse(body)
        assert events == [
            json.dumps({"text": "Hello "}),
            json.dumps({"text": "world!"}),
            "[DONE]",
        ]

        # Expected cost: (2000 * 1.0 + (300 + 200) * 2.0) / 1_000_000 = 0.003
        expected_cost = 0.003
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(expected_cost)

    logs = read_log_lines(settings.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(expected_cost)
    assert logs[0]["stream"] is True
    assert logs[0]["model"] == "gemini-fast"


def test_first_model_fails_immediately_falls_back_to_second(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, hedge_delay_seconds=5.0)

    async def gen(model: str, contents: str) -> types.GenerateContentResponse:
        if model == "gemini-fast":
            raise RuntimeError("boom")
        return make_response("from backup", prompt_tokens=1000, candidates_tokens=1000)

    fake = FakeGenAIClient(generate_handler=gen)
    app = create_app(settings=settings, client=fake)

    started = time.monotonic()
    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "failover?"})
        elapsed = time.monotonic() - started
        assert resp.status_code == 200
        assert resp.json() == {"answer": "from backup"}
        # Must fail over immediately without waiting the 5s hedge delay
        assert elapsed < 1.0

        # Billed at second model pricing: (1000*3 + 1000*6) / 1e6 = 0.009
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.009)

    assert [m for m, _ in fake.models_api.generate_calls] == ["gemini-fast", "gemini-backup"]


def test_hedged_second_model_wins_when_first_is_slow(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, hedge_delay_seconds=0.08)
    first_cancelled = False

    async def gen(model: str, contents: str) -> types.GenerateContentResponse:
        nonlocal first_cancelled
        if model == "gemini-fast":
            try:
                await asyncio.sleep(1.0)
            except asyncio.CancelledError:
                first_cancelled = True
                raise
            return make_response("from first", prompt_tokens=100, candidates_tokens=100)
        await asyncio.sleep(0.02)
        return make_response("from second", prompt_tokens=500, candidates_tokens=500)

    fake = FakeGenAIClient(generate_handler=gen)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "slow first"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "from second"}
        # Second model cost: (500*3 + 500*6) / 1e6 = 0.0045
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.0045)

    assert [m for m, _ in fake.models_api.generate_calls] == ["gemini-fast", "gemini-backup"]
    assert first_cancelled is True


def test_hedged_first_model_keeps_running_and_wins_over_slower_second(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, hedge_delay_seconds=0.05)

    async def gen(model: str, contents: str) -> types.GenerateContentResponse:
        if model == "gemini-fast":
            # Slower than hedge delay (0.05s), so second model starts,
            # but finishes at 0.12s before second model (0.05 + 0.40 = 0.45s).
            await asyncio.sleep(0.12)
            return make_response("first still won", prompt_tokens=1000, candidates_tokens=500)
        await asyncio.sleep(0.40)
        return make_response("second was slower", prompt_tokens=1000, candidates_tokens=500)

    fake = FakeGenAIClient(generate_handler=gen)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "race"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "first still won"}
        # First model cost: (1000*1 + 500*2) / 1e6 = 0.002
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.002)

    assert [m for m, _ in fake.models_api.generate_calls] == ["gemini-fast", "gemini-backup"]


def test_hedged_streaming_second_model_wins_when_first_stalls(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, hedge_delay_seconds=0.08)

    async def stream_gen(model: str, contents: str) -> AsyncIterator[types.GenerateContentResponse]:
        async def _iter() -> AsyncIterator[types.GenerateContentResponse]:
            if model == "gemini-fast":
                await asyncio.sleep(1.0)
                yield make_response("late", prompt_tokens=10, candidates_tokens=10)
            else:
                await asyncio.sleep(0.01)
                yield make_response("fast ")
                yield make_response("backup", prompt_tokens=400, candidates_tokens=200)

        return _iter()

    fake = FakeGenAIClient(stream_handler=stream_gen)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as client:
        with client.stream("POST", "/ask", json={"question": "stream race", "stream": True}) as resp:
            assert resp.status_code == 200
            body = "".join(resp.iter_text())

        events = parse_sse(body)
        assert events == [
            json.dumps({"text": "fast "}),
            json.dumps({"text": "backup"}),
            "[DONE]",
        ]
        # Second model cost: (400*3 + 200*6) / 1e6 = 0.0024
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.0024)

    assert [m for m, _ in fake.models_api.stream_calls] == ["gemini-fast", "gemini-backup"]


def test_hedged_streaming_first_model_fails_falls_back_to_second(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, hedge_delay_seconds=5.0)

    async def stream_gen(model: str, contents: str) -> AsyncIterator[types.GenerateContentResponse]:
        if model == "gemini-fast":
            raise RuntimeError("stream error")

        async def _iter() -> AsyncIterator[types.GenerateContentResponse]:
            yield make_response("recovered", prompt_tokens=100, candidates_tokens=100)

        return _iter()

    fake = FakeGenAIClient(stream_handler=stream_gen)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as client:
        with client.stream("POST", "/ask", json={"question": "stream fail", "stream": True}) as resp:
            assert resp.status_code == 200
            body = "".join(resp.iter_text())

        events = parse_sse(body)
        assert events == [json.dumps({"text": "recovered"}), "[DONE]"]


def test_hedged_second_fails_after_hedge_first_still_succeeds(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, hedge_delay_seconds=0.05)

    async def gen(model: str, contents: str) -> types.GenerateContentResponse:
        if model == "gemini-fast":
            await asyncio.sleep(0.15)
            return make_response("first survived", prompt_tokens=100, candidates_tokens=100)
        raise RuntimeError("second exploded")

    fake = FakeGenAIClient(generate_handler=gen)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "resilience"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "first survived"}


def test_both_models_fail_returns_502_and_logs_zero_cost(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)

    async def gen(model: str, contents: str) -> types.GenerateContentResponse:
        raise RuntimeError(f"{model} down")

    fake = FakeGenAIClient(generate_handler=gen)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "broken"})
        assert resp.status_code == 502
        assert client.get("/stats").json() == {"total_cost_usd": 0.0}

    logs = read_log_lines(settings.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == 0.0
    assert "error" in logs[0]


def test_cache_hits_cross_mode_and_expiration(tmp_path: Path) -> None:
    now = [1000.0]
    settings = make_settings(tmp_path, cache_seconds=3600.0)

    call_count = 0

    async def gen(model: str, contents: str) -> types.GenerateContentResponse:
        nonlocal call_count
        call_count += 1
        return make_response(f"answer-{call_count}", prompt_tokens=1000, candidates_tokens=500)

    async def stream_gen(model: str, contents: str) -> AsyncIterator[types.GenerateContentResponse]:
        nonlocal call_count
        call_count += 1

        async def _iter() -> AsyncIterator[types.GenerateContentResponse]:
            yield make_response("streamed-")
            yield make_response(f"answer-{call_count}", prompt_tokens=1000, candidates_tokens=500)

        return _iter()

    fake = FakeGenAIClient(generate_handler=gen, stream_handler=stream_gen)
    app = create_app(settings=settings, client=fake, clock=lambda: now[0])

    with TestClient(app) as client:
        # 1. First non-streaming call -> cache miss (cost 0.002)
        r1 = client.post("/ask", json={"question": "q1"})
        assert r1.json() == {"answer": "answer-1"}
        assert call_count == 1

        # 2. Second non-streaming call within TTL -> cache hit (cost 0.0)
        now[0] += 1800.0
        r2 = client.post("/ask", json={"question": "q1"})
        assert r2.json() == {"answer": "answer-1"}
        assert call_count == 1

        # 3. Streaming call for same question -> cache hit (cost 0.0)
        with client.stream("POST", "/ask", json={"question": "q1", "stream": True}) as r3:
            assert parse_sse("".join(r3.iter_text())) == [
                json.dumps({"text": "answer-1"}),
                "[DONE]",
            ]
        assert call_count == 1

        # 4. Advance past 3600s -> cache expired -> fresh call (cost 0.002)
        now[0] += 1801.0
        r4 = client.post("/ask", json={"question": "q1"})
        assert r4.json() == {"answer": "answer-2"}
        assert call_count == 2

        # 5. Streaming call for new question q2 -> populates cache (cost 0.002)
        with client.stream("POST", "/ask", json={"question": "q2", "stream": True}) as r5:
            assert parse_sse("".join(r5.iter_text())) == [
                json.dumps({"text": "streamed-"}),
                json.dumps({"text": "answer-3"}),
                "[DONE]",
            ]
        assert call_count == 3

        # 6. Non-streaming call for q2 -> cache hit (cost 0.0)
        r6 = client.post("/ask", json={"question": "q2"})
        assert r6.json() == {"answer": "streamed-answer-3"}
        assert call_count == 3

        # Total cost = 3 uncached calls * 0.002 = 0.006
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.006)

    logs = read_log_lines(settings.log_file)
    assert len(logs) == 6
    assert [entry["cost_usd"] for entry in logs] == pytest.approx(
        [0.002, 0.0, 0.0, 0.002, 0.002, 0.0]
    )
    assert [entry["cached"] for entry in logs] == [False, True, True, False, False, True]


def test_default_two_second_hedge_delay(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, hedge_delay_seconds=DEFAULT_HEDGE_DELAY_SECONDS)

    async def gen(model: str, contents: str) -> types.GenerateContentResponse:
        if model == "gemini-fast":
            await asyncio.sleep(3.5)
            return make_response("slow first", prompt_tokens=10, candidates_tokens=10)
        await asyncio.sleep(0.05)
        return make_response("hedged second", prompt_tokens=10, candidates_tokens=10)

    fake = FakeGenAIClient(generate_handler=gen)
    app = create_app(settings=settings, client=fake)

    started = time.monotonic()
    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "real 2s hedge"})
        elapsed = time.monotonic() - started
        assert resp.status_code == 200
        assert resp.json() == {"answer": "hedged second"}

    assert 1.9 <= elapsed < 3.0
    assert [m for m, _ in fake.models_api.generate_calls] == ["gemini-fast", "gemini-backup"]


def test_settings_from_env_and_defaults(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("FIRST_MODEL", "model-a")
    monkeypatch.setenv("SECOND_MODEL", "model-b")
    monkeypatch.setenv("FIRST_PRICE_IN", "0.5")
    monkeypatch.setenv("FIRST_PRICE_OUT", "1.5")
    monkeypatch.setenv("SECOND_PRICE_IN", "2.5")
    monkeypatch.setenv("SECOND_PRICE_OUT", "5.0")
    monkeypatch.delenv("CACHE_SECONDS", raising=False)
    monkeypatch.setenv("LOG_FILE", str(tmp_path / "out.jsonl"))

    cfg = Settings.from_env()
    assert cfg.first_model == ModelSpec("model-a", 0.5, 1.5)
    assert cfg.second_model == ModelSpec("model-b", 2.5, 5.0)
    assert cfg.cache_seconds == DEFAULT_CACHE_SECONDS == 3600.0
    assert cfg.hedge_delay_seconds == DEFAULT_HEDGE_DELAY_SECONDS == 2.0
    assert cfg.log_file == str(tmp_path / "out.jsonl")

    monkeypatch.setenv("CACHE_SECONDS", "120")
    cfg2 = Settings.from_env()
    assert cfg2.cache_seconds == 120.0


def test_real_google_genai_client_with_mock_transport(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", "http://mock-gemini.local")

    requested_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        requested_urls.append(url)
        assert url.startswith("http://mock-gemini.local/")
        if "streamGenerateContent" in url:
            c1 = json.dumps(
                {"candidates": [{"content": {"parts": [{"text": "Chunk 1 "}], "role": "model"}}]}
            )
            c2 = json.dumps(
                {
                    "candidates": [{"content": {"parts": [{"text": "Chunk 2"}], "role": "model"}}],
                    "usageMetadata": {"promptTokenCount": 500, "candidatesTokenCount": 250},
                }
            )
            body = f"data: {c1}\r\n\r\ndata: {c2}\r\n\r\n".encode()
            return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})
        return httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": "Real SDK answer"}], "role": "model"}}],
                "usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 500},
            },
        )

    mock_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    real_client = genai.Client(http_options=types.HttpOptions(httpx_async_client=mock_http))
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=real_client)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "sdk non-stream"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "Real SDK answer"}

        with client.stream("POST", "/ask", json={"question": "sdk stream", "stream": True}) as r2:
            assert r2.status_code == 200
            events = parse_sse("".join(r2.iter_text()))
        assert events == [
            json.dumps({"text": "Chunk 1 "}),
            json.dumps({"text": "Chunk 2"}),
            "[DONE]",
        ]

        # Cost 1: (1000*1 + 500*2) / 1e6 = 0.002
        # Cost 2: (500*1 + 250*2) / 1e6 = 0.001
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.003)

    assert len(requested_urls) == 2
    assert any("generateContent" in u and "streamGenerateContent" not in u for u in requested_urls)
    assert any("streamGenerateContent" in u for u in requested_urls)

