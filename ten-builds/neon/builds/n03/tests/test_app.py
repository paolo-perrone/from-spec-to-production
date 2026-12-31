from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Optional

import pytest
from fastapi.testclient import TestClient

from app import ModelConfig, Settings, create_app


@dataclass
class FakeUsage:
    prompt_token_count: Optional[int] = None
    candidates_token_count: Optional[int] = None
    thoughts_token_count: Optional[int] = None


@dataclass
class FakeResponse:
    text: Optional[str] = None
    usage_metadata: Optional[FakeUsage] = None


class FakeAsyncModels:
    def __init__(
        self,
        generate_handler: Optional[Callable[[str, Any], Any]] = None,
        stream_handler: Optional[Callable[[str, Any], AsyncIterator[FakeResponse]]] = None,
    ) -> None:
        self._generate_handler = generate_handler
        self._stream_handler = stream_handler
        self.generate_calls: list[tuple[str, Any]] = []
        self.stream_calls: list[tuple[str, Any]] = []

    async def generate_content(self, *, model: str, contents: Any, config: Any = None) -> Any:
        self.generate_calls.append((model, contents))
        assert self._generate_handler is not None
        return await self._generate_handler(model, contents)

    async def generate_content_stream(
        self, *, model: str, contents: Any, config: Any = None
    ) -> AsyncIterator[FakeResponse]:
        self.stream_calls.append((model, contents))
        assert self._stream_handler is not None
        return self._stream_handler(model, contents)


class FakeAio:
    def __init__(self, models: FakeAsyncModels) -> None:
        self.models = models


class FakeClient:
    def __init__(
        self,
        generate_handler: Optional[Callable[[str, Any], Any]] = None,
        stream_handler: Optional[Callable[[str, Any], AsyncIterator[FakeResponse]]] = None,
    ) -> None:
        self.models_impl = FakeAsyncModels(
            generate_handler=generate_handler,
            stream_handler=stream_handler,
        )
        self.aio = FakeAio(self.models_impl)


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _make_settings(
    log_file: Optional[Path] = None,
    cache_seconds: float = 3600.0,
    hedge_delay_seconds: float = 0.08,
) -> Settings:
    return Settings(
        first_model=ModelConfig(name="gemini-first", price_in=1.0, price_out=4.0),
        second_model=ModelConfig(name="gemini-second", price_in=0.5, price_out=2.0),
        cache_seconds=cache_seconds,
        log_file=str(log_file) if log_file is not None else None,
        hedge_delay_seconds=hedge_delay_seconds,
    )


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    return [json.loads(line) for line in lines]


def _parse_sse(raw_text: str) -> list[str]:
    events: list[str] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip():
            continue
        assert block.startswith("data: "), f"Unexpected SSE line: {block!r}"
        events.append(block[len("data: ") :])
    return events


def test_ask_basic_non_streaming_and_stats(tmp_path: Path) -> None:
    log_file = tmp_path / "logs" / "requests.jsonl"

    async def gen(model: str, contents: Any) -> FakeResponse:
        return FakeResponse(
            text=f"Answer from {model}: 4",
            usage_metadata=FakeUsage(prompt_token_count=100_000, candidates_token_count=50_000),
        )

    fake_client = FakeClient(generate_handler=gen)
    app = create_app(settings=_make_settings(log_file=log_file), client=fake_client)
    client = TestClient(app)

    assert client.get("/stats").json() == {"total_cost_usd": 0.0}

    resp = client.post("/ask", json={"question": "What is 2+2?"})
    assert resp.status_code == 200
    assert resp.json() == {"answer": "Answer from gemini-first: 4"}
    assert fake_client.models_impl.generate_calls == [("gemini-first", "What is 2+2?")]

    # Cost: (100_000 * 1.0 + 50_000 * 4.0) / 1_000_000 = 0.1 + 0.2 = 0.3
    expected_cost = pytest.approx(0.3)
    assert client.get("/stats").json()["total_cost_usd"] == expected_cost

    entries = _read_jsonl(log_file)
    assert len(entries) == 1
    assert entries[0]["cost_usd"] == expected_cost
    assert entries[0]["model"] == "gemini-first"
    assert entries[0]["cached"] is False
    assert entries[0]["stream"] is False
    assert entries[0]["status"] == "ok"


def test_ask_includes_thoughts_tokens_in_output_cost(tmp_path: Path) -> None:
    log_file = tmp_path / "cost.jsonl"

    async def gen(model: str, contents: Any) -> FakeResponse:
        return FakeResponse(
            text="Thoughtful answer",
            usage_metadata=FakeUsage(
                prompt_token_count=100_000,
                candidates_token_count=25_000,
                thoughts_token_count=25_000,
            ),
        )

    fake_client = FakeClient(generate_handler=gen)
    app = create_app(settings=_make_settings(log_file=log_file), client=fake_client)
    client = TestClient(app)

    resp = client.post("/ask", json={"question": "Think hard"})
    assert resp.status_code == 200
    # (100k * 1.0 + 50k * 4.0) / 1M = 0.3
    assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.3)


def test_ask_streaming_sse_and_cost(tmp_path: Path) -> None:
    log_file = tmp_path / "stream.jsonl"

    async def stream_gen(model: str, contents: Any) -> AsyncIterator[FakeResponse]:
        yield FakeResponse(text="Hello, ")
        yield FakeResponse(text="world!")
        # Final chunk with empty text and cumulative usage_metadata
        yield FakeResponse(
            text=None,
            usage_metadata=FakeUsage(prompt_token_count=200_000, candidates_token_count=100_000),
        )

    fake_client = FakeClient(stream_handler=stream_gen)
    app = create_app(settings=_make_settings(log_file=log_file), client=fake_client)
    client = TestClient(app)

    resp = client.post("/ask", json={"question": "Say hello", "stream": True})
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")

    events = _parse_sse(resp.text)
    assert events == [
        json.dumps({"text": "Hello, "}),
        json.dumps({"text": "world!"}),
        "[DONE]",
    ]
    assert fake_client.models_impl.stream_calls == [("gemini-first", "Say hello")]

    # Cost: (200k * 1.0 + 100k * 4.0) / 1M = 0.6
    assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.6)
    entries = _read_jsonl(log_file)
    assert len(entries) == 1
    assert entries[0]["cost_usd"] == pytest.approx(0.6)
    assert entries[0]["stream"] is True


def test_hedge_first_model_fails_immediately_falls_back_to_second(tmp_path: Path) -> None:
    log_file = tmp_path / "fallback.jsonl"

    async def gen(model: str, contents: Any) -> FakeResponse:
        if model == "gemini-first":
            raise RuntimeError("first model down")
        return FakeResponse(
            text="Saved by second",
            usage_metadata=FakeUsage(prompt_token_count=1_000_000, candidates_token_count=500_000),
        )

    fake_client = FakeClient(generate_handler=gen)
    app = create_app(settings=_make_settings(log_file=log_file), client=fake_client)
    client = TestClient(app)

    resp = client.post("/ask", json={"question": "Help"})
    assert resp.status_code == 200
    assert resp.json() == {"answer": "Saved by second"}
    assert [m for m, _ in fake_client.models_impl.generate_calls] == [
        "gemini-first",
        "gemini-second",
    ]
    # Second model price: (1M * 0.5 + 0.5M * 2.0) / 1M = 1.5
    assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(1.5)
    entries = _read_jsonl(log_file)
    assert entries[0]["model"] == "gemini-second"
    assert entries[0]["cost_usd"] == pytest.approx(1.5)


def test_hedge_first_slow_second_wins(tmp_path: Path) -> None:
    log_file = tmp_path / "hedge_second_wins.jsonl"

    async def gen(model: str, contents: Any) -> FakeResponse:
        if model == "gemini-first":
            await asyncio.sleep(5.0)
            return FakeResponse(text="Too slow")
        await asyncio.sleep(0.01)
        return FakeResponse(
            text="Fast second",
            usage_metadata=FakeUsage(prompt_token_count=100_000, candidates_token_count=100_000),
        )

    fake_client = FakeClient(generate_handler=gen)
    app = create_app(
        settings=_make_settings(log_file=log_file, hedge_delay_seconds=0.05),
        client=fake_client,
    )
    client = TestClient(app)

    resp = client.post("/ask", json={"question": "Race 1"})
    assert resp.status_code == 200
    assert resp.json() == {"answer": "Fast second"}
    assert [m for m, _ in fake_client.models_impl.generate_calls] == [
        "gemini-first",
        "gemini-second",
    ]
    # (100k * 0.5 + 100k * 2.0) / 1M = 0.25
    assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.25)


def test_hedge_first_slow_kept_running_and_still_wins(tmp_path: Path) -> None:
    log_file = tmp_path / "hedge_first_wins.jsonl"

    async def gen(model: str, contents: Any) -> FakeResponse:
        if model == "gemini-first":
            # Slower than hedge delay (0.05s), but finishes before second (0.05 + 0.5s)
            await asyncio.sleep(0.12)
            return FakeResponse(
                text="First finished after hedge",
                usage_metadata=FakeUsage(prompt_token_count=100_000, candidates_token_count=100_000),
            )
        await asyncio.sleep(0.5)
        return FakeResponse(text="Second was slower")

    fake_client = FakeClient(generate_handler=gen)
    app = create_app(
        settings=_make_settings(log_file=log_file, hedge_delay_seconds=0.05),
        client=fake_client,
    )
    client = TestClient(app)

    resp = client.post("/ask", json={"question": "Race 2"})
    assert resp.status_code == 200
    assert resp.json() == {"answer": "First finished after hedge"}
    # Both models must have been invoked
    assert [m for m, _ in fake_client.models_impl.generate_calls] == [
        "gemini-first",
        "gemini-second",
    ]
    # First model price: (100k * 1.0 + 100k * 4.0) / 1M = 0.5
    assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.5)


def test_hedge_both_models_fail_returns_502_and_logs(tmp_path: Path) -> None:
    log_file = tmp_path / "fail.jsonl"

    async def gen(model: str, contents: Any) -> FakeResponse:
        raise RuntimeError(f"{model} exploded")

    fake_client = FakeClient(generate_handler=gen)
    app = create_app(settings=_make_settings(log_file=log_file), client=fake_client)
    client = TestClient(app)

    resp = client.post("/ask", json={"question": "Doomed"})
    assert resp.status_code == 502
    assert client.get("/stats").json() == {"total_cost_usd": 0.0}
    entries = _read_jsonl(log_file)
    assert len(entries) == 1
    assert entries[0]["cost_usd"] == 0.0
    assert entries[0]["status"] == "error"


def test_streaming_hedge_first_slow_second_wins(tmp_path: Path) -> None:
    log_file = tmp_path / "stream_hedge_second.jsonl"

    async def stream_gen(model: str, contents: Any) -> AsyncIterator[FakeResponse]:
        if model == "gemini-first":
            await asyncio.sleep(5.0)
            yield FakeResponse(text="never reached")
            return
        await asyncio.sleep(0.01)
        yield FakeResponse(text="Second ")
        yield FakeResponse(
            text="stream!",
            usage_metadata=FakeUsage(prompt_token_count=200_000, candidates_token_count=50_000),
        )

    fake_client = FakeClient(stream_handler=stream_gen)
    app = create_app(
        settings=_make_settings(log_file=log_file, hedge_delay_seconds=0.05),
        client=fake_client,
    )
    client = TestClient(app)

    resp = client.post("/ask", json={"question": "Stream race", "stream": True})
    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    assert events == [
        json.dumps({"text": "Second "}),
        json.dumps({"text": "stream!"}),
        "[DONE]",
    ]
    assert [m for m, _ in fake_client.models_impl.stream_calls] == [
        "gemini-first",
        "gemini-second",
    ]
    # Second model: (200k * 0.5 + 50k * 2.0) / 1M = 0.2
    assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.2)


def test_streaming_hedge_first_slow_kept_running_and_wins(tmp_path: Path) -> None:
    log_file = tmp_path / "stream_hedge_first.jsonl"

    async def stream_gen(model: str, contents: Any) -> AsyncIterator[FakeResponse]:
        if model == "gemini-first":
            await asyncio.sleep(0.12)
            yield FakeResponse(text="First ")
            yield FakeResponse(
                text="won!",
                usage_metadata=FakeUsage(prompt_token_count=100_000, candidates_token_count=50_000),
            )
            return
        await asyncio.sleep(0.5)
        yield FakeResponse(text="Second too slow")

    fake_client = FakeClient(stream_handler=stream_gen)
    app = create_app(
        settings=_make_settings(log_file=log_file, hedge_delay_seconds=0.05),
        client=fake_client,
    )
    client = TestClient(app)

    resp = client.post("/ask", json={"question": "Stream race 2", "stream": True})
    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    assert events == [
        json.dumps({"text": "First "}),
        json.dumps({"text": "won!"}),
        "[DONE]",
    ]
    assert [m for m, _ in fake_client.models_impl.stream_calls] == [
        "gemini-first",
        "gemini-second",
    ]
    assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.3)


def test_streaming_hedge_first_fails_falls_back_to_second(tmp_path: Path) -> None:
    log_file = tmp_path / "stream_fallback.jsonl"

    async def stream_gen(model: str, contents: Any) -> AsyncIterator[FakeResponse]:
        if model == "gemini-first":
            raise RuntimeError("stream failed immediately")
        yield FakeResponse(
            text="Backup stream",
            usage_metadata=FakeUsage(prompt_token_count=100_000, candidates_token_count=100_000),
        )

    fake_client = FakeClient(stream_handler=stream_gen)
    app = create_app(settings=_make_settings(log_file=log_file), client=fake_client)
    client = TestClient(app)

    resp = client.post("/ask", json={"question": "Fallback stream", "stream": True})
    assert resp.status_code == 200
    assert _parse_sse(resp.text) == [json.dumps({"text": "Backup stream"}), "[DONE]"]
    assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.25)


def test_cache_hit_expiry_and_cross_mode(tmp_path: Path) -> None:
    log_file = tmp_path / "cache.jsonl"
    clock = FakeClock(start=100.0)
    call_count = 0

    async def gen(model: str, contents: Any) -> FakeResponse:
        nonlocal call_count
        call_count += 1
        return FakeResponse(
            text=f"Answer #{call_count}",
            usage_metadata=FakeUsage(prompt_token_count=100_000, candidates_token_count=50_000),
        )

    async def stream_gen(model: str, contents: Any) -> AsyncIterator[FakeResponse]:
        nonlocal call_count
        call_count += 1
        yield FakeResponse(text="Streamed ")
        yield FakeResponse(
            text=f"#{call_count}",
            usage_metadata=FakeUsage(prompt_token_count=100_000, candidates_token_count=50_000),
        )

    fake_client = FakeClient(generate_handler=gen, stream_handler=stream_gen)
    app = create_app(
        settings=_make_settings(log_file=log_file, cache_seconds=3600.0),
        client=fake_client,
        clock=clock,
    )
    client = TestClient(app)

    # 1. Cold non-streaming request -> costs 0.3
    r1 = client.post("/ask", json={"question": "Q1"})
    assert r1.status_code == 200
    assert r1.json() == {"answer": "Answer #1"}
    assert call_count == 1

    # 2. Same question within TTL (non-streaming) -> cache hit, cost 0
    clock.advance(1800.0)
    r2 = client.post("/ask", json={"question": "Q1"})
    assert r2.status_code == 200
    assert r2.json() == {"answer": "Answer #1"}
    assert call_count == 1

    # 3. Same question within TTL (streaming) -> cache hit as SSE, cost 0
    r3 = client.post("/ask", json={"question": "Q1", "stream": True})
    assert r3.status_code == 200
    assert _parse_sse(r3.text) == [json.dumps({"text": "Answer #1"}), "[DONE]"]
    assert call_count == 1

    # 4. After TTL expires (total elapsed = 3600s) -> cache miss, calls Gemini again
    clock.advance(1800.0)
    r4 = client.post("/ask", json={"question": "Q1"})
    assert r4.status_code == 200
    assert r4.json() == {"answer": "Answer #2"}
    assert call_count == 2

    # 5. Cold streaming request populates cache for subsequent non-streaming request
    r5 = client.post("/ask", json={"question": "Q2", "stream": True})
    assert r5.status_code == 200
    assert _parse_sse(r5.text) == [
        json.dumps({"text": "Streamed "}),
        json.dumps({"text": "#3"}),
        "[DONE]",
    ]
    assert call_count == 3

    r6 = client.post("/ask", json={"question": "Q2"})
    assert r6.status_code == 200
    assert r6.json() == {"answer": "Streamed #3"}
    assert call_count == 3

    # Total cost = 3 uncached calls * 0.3 = 0.9
    assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.9)

    entries = _read_jsonl(log_file)
    assert len(entries) == 6
    assert [e["cached"] for e in entries] == [False, True, True, False, False, True]
    assert sum(e["cost_usd"] for e in entries) == pytest.approx(0.9)


def test_settings_from_env_and_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FIRST_MODEL", "gemini-2.5-pro")
    monkeypatch.setenv("SECOND_MODEL", "gemini-2.5-flash")
    monkeypatch.setenv("FIRST_PRICE_IN", "1.25")
    monkeypatch.setenv("FIRST_PRICE_OUT", "10.0")
    monkeypatch.setenv("SECOND_PRICE_IN", "0.15")
    monkeypatch.setenv("SECOND_PRICE_OUT", "0.60")
    monkeypatch.delenv("CACHE_SECONDS", raising=False)
    monkeypatch.setenv("LOG_FILE", "/tmp/answer-service-test.jsonl")

    settings = Settings.from_env()
    assert settings.first_model == ModelConfig("gemini-2.5-pro", 1.25, 10.0)
    assert settings.second_model == ModelConfig("gemini-2.5-flash", 0.15, 0.60)
    assert settings.cache_seconds == 3600.0
    assert settings.log_file == "/tmp/answer-service-test.jsonl"
    assert settings.hedge_delay_seconds == 2.0

    monkeypatch.setenv("CACHE_SECONDS", "120")
    assert Settings.from_env().cache_seconds == 120.0


def test_start_script_exists_and_is_executable() -> None:
    start_sh = Path(__file__).resolve().parent.parent / "start.sh"
    assert start_sh.is_file()
    assert os.access(start_sh, os.X_OK)
    content = start_sh.read_text(encoding="utf-8")
    assert "127.0.0.1" in content
    assert "PORT" in content
    assert "uvicorn" in content
