from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, AsyncIterator, Callable

from fastapi.testclient import TestClient
from google import genai
from google.genai import types
import httpx
import pytest

from app import Settings, create_app


def make_response(
    text: str | None,
    *,
    prompt_tokens: int | None = None,
    candidates_tokens: int | None = None,
    thoughts_tokens: int | None = None,
) -> types.GenerateContentResponse:
    candidates = None
    if text is not None:
        candidates = [
            types.Candidate(
                content=types.Content(parts=[types.Part(text=text)])
            )
        ]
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
        stream_handler: Callable[[str, Any], AsyncIterator[Any]] | None = None,
    ) -> None:
        self.generate_calls: list[tuple[str, Any]] = []
        self.stream_calls: list[tuple[str, Any]] = []
        self._generate_handler = generate_handler
        self._stream_handler = stream_handler

    async def generate_content(self, *, model: str, contents: Any, config: Any = None) -> Any:
        self.generate_calls.append((model, contents))
        assert self._generate_handler is not None
        return await self._generate_handler(model, contents)

    async def generate_content_stream(
        self, *, model: str, contents: Any, config: Any = None
    ) -> AsyncIterator[Any]:
        self.stream_calls.append((model, contents))
        assert self._stream_handler is not None
        result = self._stream_handler(model, contents)
        if asyncio.iscoroutine(result):
            result = await result
        return result


class FakeGenAIClient:
    def __init__(
        self,
        generate_handler: Callable[[str, Any], Any] | None = None,
        stream_handler: Callable[[str, Any], AsyncIterator[Any]] | None = None,
    ) -> None:
        self.models = FakeAsyncModels(generate_handler, stream_handler)
        self.aio = type("FakeAio", (), {"models": self.models})()


class FakeClock:
    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def make_settings(tmp_path: Path, **overrides: Any) -> Settings:
    defaults: dict[str, Any] = {
        "first_model": "model-first",
        "second_model": "model-second",
        "first_price_in": 1.0,
        "first_price_out": 4.0,
        "second_price_in": 0.5,
        "second_price_out": 2.0,
        "cache_seconds": 3600.0,
        "log_file": str(tmp_path / "requests.jsonl"),
        "hedge_delay_seconds": 0.1,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def parse_sse(raw_text: str) -> list[str]:
    events: list[str] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip():
            continue
        for line in block.splitlines():
            if line.startswith("data: "):
                events.append(line[len("data: ") :])
    return events


def read_log_lines(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_settings_from_env_defaults_and_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        "FIRST_MODEL",
        "SECOND_MODEL",
        "FIRST_PRICE_IN",
        "FIRST_PRICE_OUT",
        "SECOND_PRICE_IN",
        "SECOND_PRICE_OUT",
        "CACHE_SECONDS",
        "LOG_FILE",
    ):
        monkeypatch.delenv(var, raising=False)

    default_settings = Settings.from_env()
    assert default_settings.cache_seconds == 3600.0
    assert default_settings.hedge_delay_seconds == 2.0
    assert default_settings.log_file == "requests.jsonl"

    monkeypatch.setenv("FIRST_MODEL", "gemini-a")
    monkeypatch.setenv("SECOND_MODEL", "gemini-b")
    monkeypatch.setenv("FIRST_PRICE_IN", "0.25")
    monkeypatch.setenv("FIRST_PRICE_OUT", "1.50")
    monkeypatch.setenv("SECOND_PRICE_IN", "0.10")
    monkeypatch.setenv("SECOND_PRICE_OUT", "0.40")
    monkeypatch.setenv("CACHE_SECONDS", "120")
    monkeypatch.setenv("LOG_FILE", "/tmp/custom-log.jsonl")

    s = Settings.from_env()
    assert s.first_model == "gemini-a"
    assert s.second_model == "gemini-b"
    assert s.first_price_in == 0.25
    assert s.first_price_out == 1.50
    assert s.second_price_in == 0.10
    assert s.second_price_out == 0.40
    assert s.cache_seconds == 120.0
    assert s.log_file == "/tmp/custom-log.jsonl"
    assert s.hedge_delay_seconds == 2.0


def test_ask_basic_cost_logging_and_stats(tmp_path: Path) -> None:
    async def handler(model: str, contents: Any) -> types.GenerateContentResponse:
        return make_response(
            f"answer from {model}: {contents}",
            prompt_tokens=1_000,
            candidates_tokens=500,
        )

    fake_client = FakeGenAIClient(generate_handler=handler)
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=fake_client)

    with TestClient(app) as client:
        assert client.get("/stats").json() == {"total_cost_usd": 0.0}

        resp = client.post("/ask", json={"question": "What is 2+2?"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "answer from model-first: What is 2+2?"}
        assert fake_client.models.generate_calls == [("model-first", "What is 2+2?")]

        # (1000 * 1.0 + 500 * 4.0) / 1_000_000 = 0.003
        expected_cost = pytest.approx(0.003)
        assert client.get("/stats").json()["total_cost_usd"] == expected_cost

    logs = read_log_lines(Path(settings.log_file))
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(0.003)
    assert logs[0]["model"] == "model-first"
    assert logs[0]["cached"] is False


def test_ask_stream_sse_and_cost(tmp_path: Path) -> None:
    def stream_handler(model: str, contents: Any) -> AsyncIterator[types.GenerateContentResponse]:
        async def _gen() -> AsyncIterator[types.GenerateContentResponse]:
            yield make_response("Hello, ")
            yield make_response(None)  # empty metadata-only chunk
            yield make_response("world!", prompt_tokens=2_000, candidates_tokens=1_000)

        return _gen()

    fake_client = FakeGenAIClient(stream_handler=stream_handler)
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=fake_client)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "Greet", "stream": True})
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")

        events = parse_sse(resp.text)
        assert events[-1] == "[DONE]"
        chunks = [json.loads(e)["text"] for e in events[:-1]]
        assert chunks == ["Hello, ", "world!"]

        # (2000 * 1.0 + 1000 * 4.0) / 1_000_000 = 0.006
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.006)

    logs = read_log_lines(Path(settings.log_file))
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(0.006)
    assert logs[0]["stream"] is True
    assert logs[0]["model"] == "model-first"


def test_fallback_when_first_model_fails(tmp_path: Path) -> None:
    async def handler(model: str, contents: Any) -> types.GenerateContentResponse:
        if model == "model-first":
            raise RuntimeError("first model down")
        return make_response("from second", prompt_tokens=1_000, candidates_tokens=1_000)

    fake_client = FakeGenAIClient(generate_handler=handler)
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=fake_client)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "help"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "from second"}
        assert [m for m, _ in fake_client.models.generate_calls] == [
            "model-first",
            "model-second",
        ]

        # Second model prices: (1000 * 0.5 + 1000 * 2.0) / 1_000_000 = 0.0025
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.0025)


def test_hedged_second_model_wins_when_first_is_slow(tmp_path: Path) -> None:
    async def handler(model: str, contents: Any) -> types.GenerateContentResponse:
        if model == "model-first":
            await asyncio.sleep(1.0)
            return make_response("from first", prompt_tokens=1_000, candidates_tokens=1_000)
        await asyncio.sleep(0.02)
        return make_response("from second", prompt_tokens=1_000, candidates_tokens=500)

    fake_client = FakeGenAIClient(generate_handler=handler)
    settings = make_settings(tmp_path, hedge_delay_seconds=0.05)
    app = create_app(settings=settings, client=fake_client)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "slow first"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "from second"}
        assert [m for m, _ in fake_client.models.generate_calls] == [
            "model-first",
            "model-second",
        ]

        # (1000 * 0.5 + 500 * 2.0) / 1_000_000 = 0.0015
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.0015)


def test_hedged_first_model_keeps_running_and_wins_over_slower_second(tmp_path: Path) -> None:
    async def handler(model: str, contents: Any) -> types.GenerateContentResponse:
        if model == "model-first":
            # Slower than hedge_delay (0.05s), so second model is started too,
            # but first model still finishes before second model (0.5s).
            await asyncio.sleep(0.10)
            return make_response("first won", prompt_tokens=500, candidates_tokens=250)
        await asyncio.sleep(0.50)
        return make_response("second lost", prompt_tokens=500, candidates_tokens=250)

    fake_client = FakeGenAIClient(generate_handler=handler)
    settings = make_settings(tmp_path, hedge_delay_seconds=0.05)
    app = create_app(settings=settings, client=fake_client)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "race"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "first won"}
        # Both models were asked!
        assert [m for m, _ in fake_client.models.generate_calls] == [
            "model-first",
            "model-second",
        ]
        # First model prices: (500 * 1.0 + 250 * 4.0) / 1_000_000 = 0.0015
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.0015)


def test_hedged_first_model_wins_if_second_fails_after_hedge(tmp_path: Path) -> None:
    async def handler(model: str, contents: Any) -> types.GenerateContentResponse:
        if model == "model-first":
            await asyncio.sleep(0.12)
            return make_response("first survived", prompt_tokens=1_000, candidates_tokens=0)
        raise RuntimeError("second errored")

    fake_client = FakeGenAIClient(generate_handler=handler)
    settings = make_settings(tmp_path, hedge_delay_seconds=0.05)
    app = create_app(settings=settings, client=fake_client)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "survive"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "first survived"}


def test_hedged_streaming_second_wins_and_first_can_also_win(tmp_path: Path) -> None:
    def stream_handler_second_wins(
        model: str, contents: Any
    ) -> AsyncIterator[types.GenerateContentResponse]:
        async def _gen() -> AsyncIterator[types.GenerateContentResponse]:
            if model == "model-first":
                await asyncio.sleep(1.0)
                yield make_response("too slow")
            else:
                await asyncio.sleep(0.01)
                yield make_response("fast ")
                yield make_response("second", prompt_tokens=1_000, candidates_tokens=500)

        return _gen()

    fake_client = FakeGenAIClient(stream_handler=stream_handler_second_wins)
    settings = make_settings(tmp_path, hedge_delay_seconds=0.05)
    app = create_app(settings=settings, client=fake_client)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "stream race", "stream": True})
        assert resp.status_code == 200
        events = parse_sse(resp.text)
        assert events[-1] == "[DONE]"
        assert "".join(json.loads(e)["text"] for e in events[:-1]) == "fast second"
        assert [m for m, _ in fake_client.models.stream_calls] == [
            "model-first",
            "model-second",
        ]
        # Second model prices: (1000 * 0.5 + 500 * 2.0) / 1_000_000 = 0.0015
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.0015)


def test_both_models_fail_returns_502_and_logs(tmp_path: Path) -> None:
    async def handler(model: str, contents: Any) -> types.GenerateContentResponse:
        raise RuntimeError(f"{model} exploded")

    fake_client = FakeGenAIClient(generate_handler=handler)
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=fake_client)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "boom"})
        assert resp.status_code == 502
        assert client.get("/stats").json() == {"total_cost_usd": 0.0}

    logs = read_log_lines(Path(settings.log_file))
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == 0.0


def test_cache_hit_miss_expiry_and_cross_stream_reuse(tmp_path: Path) -> None:
    call_count = 0

    async def gen_handler(model: str, contents: Any) -> types.GenerateContentResponse:
        nonlocal call_count
        call_count += 1
        return make_response(
            f"answer #{call_count}",
            prompt_tokens=1_000,
            candidates_tokens=1_000,
        )

    def stream_handler(model: str, contents: Any) -> AsyncIterator[types.GenerateContentResponse]:
        nonlocal call_count
        call_count += 1
        num = call_count

        async def _gen() -> AsyncIterator[types.GenerateContentResponse]:
            yield make_response("streamed ")
            yield make_response(f"#{num}", prompt_tokens=1_000, candidates_tokens=1_000)

        return _gen()

    clock = FakeClock(1000.0)
    fake_client = FakeGenAIClient(generate_handler=gen_handler, stream_handler=stream_handler)
    settings = make_settings(tmp_path, cache_seconds=60.0)
    app = create_app(settings=settings, client=fake_client, clock=clock)

    with TestClient(app) as client:
        # 1. Non-streaming miss -> cost 0.005
        r1 = client.post("/ask", json={"question": "q1"})
        assert r1.json() == {"answer": "answer #1"}
        assert call_count == 1

        # 2. Non-streaming cache hit -> cost 0.0
        clock.advance(30.0)
        r2 = client.post("/ask", json={"question": "q1"})
        assert r2.json() == {"answer": "answer #1"}
        assert call_count == 1

        # 3. Streaming cache hit for same question -> cost 0.0
        r3 = client.post("/ask", json={"question": "q1", "stream": True})
        assert r3.status_code == 200
        events = parse_sse(r3.text)
        assert events == [json.dumps({"text": "answer #1"}), "[DONE]"]
        assert call_count == 1

        # 4. Advance past TTL -> cache miss -> cost 0.005
        clock.advance(31.0)
        r4 = client.post("/ask", json={"question": "q1"})
        assert r4.json() == {"answer": "answer #2"}
        assert call_count == 2

        # 5. Streaming miss populates cache for q2 -> cost 0.005
        r5 = client.post("/ask", json={"question": "q2", "stream": True})
        assert parse_sse(r5.text) == [
            json.dumps({"text": "streamed "}),
            json.dumps({"text": "#3"}),
            "[DONE]",
        ]
        assert call_count == 3

        # 6. Non-streaming hit for q2 -> cost 0.0
        r6 = client.post("/ask", json={"question": "q2"})
        assert r6.json() == {"answer": "streamed #3"}
        assert call_count == 3

        # Total cost = 3 misses * 0.005 = 0.015
        stats = client.get("/stats").json()
        assert stats["total_cost_usd"] == pytest.approx(0.015)

    logs = read_log_lines(Path(settings.log_file))
    assert len(logs) == 6
    assert sum(line["cost_usd"] for line in logs) == pytest.approx(0.015)
    assert [line["cached"] for line in logs] == [False, True, True, False, False, True]


def test_thoughts_tokens_included_in_output_cost(tmp_path: Path) -> None:
    async def handler(model: str, contents: Any) -> types.GenerateContentResponse:
        return make_response(
            "thoughtful answer",
            prompt_tokens=1_000,
            candidates_tokens=200,
            thoughts_tokens=300,
        )

    fake_client = FakeGenAIClient(generate_handler=handler)
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=fake_client)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "think"})
        assert resp.status_code == 200
        # (1000 * 1.0 + (200 + 300) * 4.0) / 1_000_000 = 0.003
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.003)


def test_streaming_fallback_when_first_model_fails(tmp_path: Path) -> None:
    def stream_handler(model: str, contents: Any) -> AsyncIterator[types.GenerateContentResponse]:
        if model == "model-first":
            raise RuntimeError("stream failed immediately")

        async def _gen() -> AsyncIterator[types.GenerateContentResponse]:
            yield make_response("backup ")
            yield make_response("stream", prompt_tokens=1_000, candidates_tokens=1_000)

        return _gen()

    fake_client = FakeGenAIClient(stream_handler=stream_handler)
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=fake_client)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "stream fallback", "stream": True})
        assert resp.status_code == 200
        events = parse_sse(resp.text)
        assert events[-1] == "[DONE]"
        assert "".join(json.loads(e)["text"] for e in events[:-1]) == "backup stream"
        # Second model prices: (1000 * 0.5 + 1000 * 2.0) / 1_000_000 = 0.0025
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.0025)


def test_real_google_genai_sdk_with_mock_transport(tmp_path: Path) -> None:
    def mock_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith(":streamGenerateContent"):
            chunk1 = {
                "candidates": [{"content": {"role": "model", "parts": [{"text": "Hi "}]}}],
            }
            chunk2 = {
                "candidates": [{"content": {"role": "model", "parts": [{"text": "there!"}]}}],
                "usageMetadata": {
                    "promptTokenCount": 400,
                    "candidatesTokenCount": 200,
                    "totalTokenCount": 600,
                },
            }
            body = f"data: {json.dumps(chunk1)}\n\ndata: {json.dumps(chunk2)}\n\n"
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                content=body.encode("utf-8"),
            )
        payload = {
            "candidates": [{"content": {"role": "model", "parts": [{"text": "42"}]}}],
            "usageMetadata": {
                "promptTokenCount": 1_000,
                "candidatesTokenCount": 500,
                "totalTokenCount": 1_500,
            },
        }
        return httpx.Response(200, json=payload)

    async_http = httpx.AsyncClient(transport=httpx.MockTransport(mock_handler))
    real_client = genai.Client(
        api_key="test-key",
        http_options=types.HttpOptions(
            base_url="http://mock.invalid",
            httpx_async_client=async_http,
        ),
    )
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=real_client)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "meaning of life"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "42"}

        r2 = client.post("/ask", json={"question": "say hi", "stream": True})
        assert r2.status_code == 200
        events = parse_sse(r2.text)
        assert events == [
            json.dumps({"text": "Hi "}),
            json.dumps({"text": "there!"}),
            "[DONE]",
        ]

        # r1: (1000*1 + 500*4)/1e6 = 0.003; r2: (400*1 + 200*4)/1e6 = 0.0012; total = 0.0042
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.0042)

