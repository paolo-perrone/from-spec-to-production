from __future__ import annotations

import asyncio
import json
import os
import stat
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import Config, create_app


def make_usage(prompt_tokens: int, candidate_tokens: int, thoughts_tokens: int | None = None):
    return SimpleNamespace(
        prompt_token_count=prompt_tokens,
        candidates_token_count=candidate_tokens,
        thoughts_token_count=thoughts_tokens,
    )


def make_response(text: str | None, prompt_tokens: int = 0, candidate_tokens: int = 0):
    return SimpleNamespace(
        text=text,
        usage_metadata=make_usage(prompt_tokens, candidate_tokens),
    )


class FakeAsyncModels:
    def __init__(self, generate_handler=None, stream_handler=None):
        self._generate_handler = generate_handler
        self._stream_handler = stream_handler
        self.generate_calls: list[tuple[str, Any]] = []
        self.stream_calls: list[tuple[str, Any]] = []

    async def generate_content(self, *, model: str, contents: Any, config: Any = None):
        self.generate_calls.append((model, contents))
        return await self._generate_handler(model, contents)

    async def generate_content_stream(self, *, model: str, contents: Any, config: Any = None):
        self.stream_calls.append((model, contents))
        return await self._stream_handler(model, contents)


class FakeGenAIClient:
    def __init__(self, generate_handler=None, stream_handler=None):
        self.models = FakeAsyncModels(generate_handler, stream_handler)
        self.aio = SimpleNamespace(models=self.models)


def make_config(
    tmp_path: Path,
    *,
    cache_seconds: float = 3600.0,
    hedge_delay_seconds: float = 0.05,
) -> Config:
    return Config(
        first_model="gemini-first",
        second_model="gemini-second",
        first_price_in=1.0,
        first_price_out=4.0,
        second_price_in=0.25,
        second_price_out=1.0,
        cache_seconds=cache_seconds,
        log_file=str(tmp_path / "requests.jsonl"),
        hedge_delay_seconds=hedge_delay_seconds,
    )


def parse_sse_events(raw_text: str) -> list[str]:
    events: list[str] = []
    for line in raw_text.splitlines():
        if line.startswith("data: "):
            events.append(line[len("data: "):])
    return events


def read_log_lines(log_path: Path) -> list[dict[str, Any]]:
    lines = log_path.read_text(encoding="utf-8").strip().splitlines()
    return [json.loads(line) for line in lines]


def test_ask_non_streaming_basic_and_cost_logging(tmp_path: Path):
    async def gen(model: str, contents: str):
        assert model == "gemini-first"
        return make_response(f"Answer to: {contents}", prompt_tokens=1_000_000, candidate_tokens=500_000)

    fake = FakeGenAIClient(generate_handler=gen)
    cfg = make_config(tmp_path)
    app = create_app(config=cfg, client=fake)

    with TestClient(app) as client:
        assert client.get("/stats").json() == {"total_cost_usd": 0.0}

        resp = client.post("/ask", json={"question": "What is 2+2?"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "Answer to: What is 2+2?"}

        # Cost = (1_000_000 * 1.0 + 500_000 * 4.0) / 1_000_000 = 3.0
        stats = client.get("/stats").json()
        assert stats["total_cost_usd"] == pytest.approx(3.0)

    logs = read_log_lines(Path(cfg.log_file))
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(3.0)
    assert logs[0]["model"] == "gemini-first"
    assert logs[0]["cached"] is False


def test_ask_streaming_sse_format_and_cost(tmp_path: Path):
    async def stream(model: str, contents: str):
        async def _gen():
            yield SimpleNamespace(text="Hello", usage_metadata=None)
            await asyncio.sleep(0.01)
            yield SimpleNamespace(text=", ", usage_metadata=None)
            await asyncio.sleep(0.01)
            yield SimpleNamespace(
                text="world!",
                usage_metadata=make_usage(200_000, 100_000),
            )

        return _gen()

    fake = FakeGenAIClient(stream_handler=stream)
    cfg = make_config(tmp_path)
    app = create_app(config=cfg, client=fake)

    with TestClient(app) as client:
        with client.stream("POST", "/ask", json={"question": "Say hi", "stream": True}) as resp:
            assert resp.status_code == 200
            assert resp.headers["content-type"].startswith("text/event-stream")
            body = "".join(resp.iter_text())

        events = parse_sse_events(body)
        assert events == [
            json.dumps({"text": "Hello"}),
            json.dumps({"text": ", "}),
            json.dumps({"text": "world!"}),
            "[DONE]",
        ]

        # Cost = (200_000 * 1.0 + 100_000 * 4.0) / 1_000_000 = 0.6
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.6)

    logs = read_log_lines(Path(cfg.log_file))
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(0.6)
    assert logs[0]["stream"] is True


def test_fallback_when_first_model_fails_non_streaming(tmp_path: Path):
    async def gen(model: str, contents: str):
        if model == "gemini-first":
            raise RuntimeError("first model down")
        return make_response("from second", prompt_tokens=1_000_000, candidate_tokens=1_000_000)

    fake = FakeGenAIClient(generate_handler=gen)
    cfg = make_config(tmp_path, hedge_delay_seconds=5.0)
    app = create_app(config=cfg, client=fake)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "fallback?"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "from second"}
        # Second model prices: 0.25 in + 1.0 out = 1.25
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(1.25)

    assert [m for m, _ in fake.models.generate_calls] == ["gemini-first", "gemini-second"]


def test_hedge_on_timeout_second_wins_non_streaming(tmp_path: Path):
    async def gen(model: str, contents: str):
        if model == "gemini-first":
            await asyncio.sleep(0.5)
            return make_response("slow first", prompt_tokens=1_000_000, candidate_tokens=0)
        await asyncio.sleep(0.01)
        return make_response("fast second", prompt_tokens=1_000_000, candidate_tokens=0)

    fake = FakeGenAIClient(generate_handler=gen)
    cfg = make_config(tmp_path, hedge_delay_seconds=0.05)
    app = create_app(config=cfg, client=fake)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "race second"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "fast second"}
        # Second model price: 0.25
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.25)

    assert [m for m, _ in fake.models.generate_calls] == ["gemini-first", "gemini-second"]


def test_hedge_on_timeout_first_still_runs_and_wins(tmp_path: Path):
    """After hedge delay, second model starts, but first keeps running and wins if it finishes first."""
    second_started = False

    async def gen(model: str, contents: str):
        nonlocal second_started
        if model == "gemini-first":
            # Slower than 0.05s hedge delay, but faster than second model
            await asyncio.sleep(0.10)
            return make_response("first still won", prompt_tokens=1_000_000, candidate_tokens=0)
        second_started = True
        await asyncio.sleep(0.50)
        return make_response("slower second", prompt_tokens=1_000_000, candidate_tokens=0)

    fake = FakeGenAIClient(generate_handler=gen)
    cfg = make_config(tmp_path, hedge_delay_seconds=0.05)
    app = create_app(config=cfg, client=fake)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "race first"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "first still won"}
        # First model price: 1.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(1.0)

    assert second_started is True
    assert [m for m, _ in fake.models.generate_calls] == ["gemini-first", "gemini-second"]


def test_hedge_second_fails_but_first_succeeds(tmp_path: Path):
    async def gen(model: str, contents: str):
        if model == "gemini-first":
            await asyncio.sleep(0.10)
            return make_response("first survived", prompt_tokens=500_000, candidate_tokens=0)
        raise RuntimeError("second exploded")

    fake = FakeGenAIClient(generate_handler=gen)
    cfg = make_config(tmp_path, hedge_delay_seconds=0.04)
    app = create_app(config=cfg, client=fake)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "resilience"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "first survived"}
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.5)


def test_both_models_fail_returns_502(tmp_path: Path):
    async def gen(model: str, contents: str):
        raise RuntimeError(f"{model} failed")

    fake = FakeGenAIClient(generate_handler=gen)
    cfg = make_config(tmp_path)
    app = create_app(config=cfg, client=fake)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "boom"})
        assert resp.status_code == 502
        assert client.get("/stats").json()["total_cost_usd"] == 0.0

    logs = read_log_lines(Path(cfg.log_file))
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == 0.0


def test_streaming_hedge_on_timeout_second_wins(tmp_path: Path):
    async def stream(model: str, contents: str):
        async def _gen():
            if model == "gemini-first":
                await asyncio.sleep(0.5)
                yield SimpleNamespace(text="late first", usage_metadata=make_usage(100_000, 100_000))
            else:
                await asyncio.sleep(0.01)
                yield SimpleNamespace(text="part1-", usage_metadata=None)
                yield SimpleNamespace(text="part2", usage_metadata=make_usage(1_000_000, 1_000_000))

        return _gen()

    fake = FakeGenAIClient(stream_handler=stream)
    cfg = make_config(tmp_path, hedge_delay_seconds=0.05)
    app = create_app(config=cfg, client=fake)

    with TestClient(app) as client:
        with client.stream("POST", "/ask", json={"question": "stream race", "stream": True}) as resp:
            assert resp.status_code == 200
            body = "".join(resp.iter_text())

        events = parse_sse_events(body)
        assert events == [
            json.dumps({"text": "part1-"}),
            json.dumps({"text": "part2"}),
            "[DONE]",
        ]
        # Second model prices: 0.25 + 1.0 = 1.25
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(1.25)

    assert [m for m, _ in fake.models.stream_calls] == ["gemini-first", "gemini-second"]


def test_streaming_fallback_when_first_fails(tmp_path: Path):
    async def stream(model: str, contents: str):
        if model == "gemini-first":
            raise RuntimeError("stream open failed")

        async def _gen():
            yield SimpleNamespace(text="recovered", usage_metadata=make_usage(400_000, 0))

        return _gen()

    fake = FakeGenAIClient(stream_handler=stream)
    cfg = make_config(tmp_path, hedge_delay_seconds=5.0)
    app = create_app(config=cfg, client=fake)

    with TestClient(app) as client:
        with client.stream("POST", "/ask", json={"question": "stream err", "stream": True}) as resp:
            assert resp.status_code == 200
            body = "".join(resp.iter_text())

        assert parse_sse_events(body) == [json.dumps({"text": "recovered"}), "[DONE]"]
        # Second model: 400_000 * 0.25 / 1_000_000 = 0.1
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.1)


def test_cache_hits_across_non_streaming_and_streaming_and_expiry(tmp_path: Path):
    now = [1000.0]

    async def gen(model: str, contents: str):
        return make_response(f"fresh-{len(fake.models.generate_calls)}", prompt_tokens=1_000_000, candidate_tokens=0)

    async def stream(model: str, contents: str):
        async def _gen():
            yield SimpleNamespace(text="streamed-", usage_metadata=None)
            yield SimpleNamespace(text="answer", usage_metadata=make_usage(1_000_000, 0))

        return _gen()

    fake = FakeGenAIClient(generate_handler=gen, stream_handler=stream)
    cfg = make_config(tmp_path, cache_seconds=3600.0)
    app = create_app(config=cfg, client=fake, clock=lambda: now[0])

    with TestClient(app) as client:
        # 1. First non-streaming call -> miss, costs $1.00
        r1 = client.post("/ask", json={"question": "q1"})
        assert r1.json() == {"answer": "fresh-1"}
        assert len(fake.models.generate_calls) == 1

        # 2. Second non-streaming call within 1 hour -> cache hit, costs $0.00
        now[0] += 1800.0
        r2 = client.post("/ask", json={"question": "q1"})
        assert r2.json() == {"answer": "fresh-1"}
        assert len(fake.models.generate_calls) == 1

        # 3. Streaming call for same cached question -> cache hit as SSE, costs $0.00
        with client.stream("POST", "/ask", json={"question": "q1", "stream": True}) as r3:
            body = "".join(r3.iter_text())
        assert parse_sse_events(body) == [json.dumps({"text": "fresh-1"}), "[DONE]"]
        assert len(fake.models.stream_calls) == 0

        # 4. After 3600s -> expired, calls model again, costs another $1.00
        now[0] += 1801.0
        r4 = client.post("/ask", json={"question": "q1"})
        assert r4.json() == {"answer": "fresh-2"}
        assert len(fake.models.generate_calls) == 2

        # 5. Streaming miss caches full answer for subsequent non-streaming call
        with client.stream("POST", "/ask", json={"question": "q2", "stream": True}) as r5:
            body = "".join(r5.iter_text())
        assert parse_sse_events(body) == [
            json.dumps({"text": "streamed-"}),
            json.dumps({"text": "answer"}),
            "[DONE]",
        ]
        assert len(fake.models.stream_calls) == 1

        r6 = client.post("/ask", json={"question": "q2"})
        assert r6.json() == {"answer": "streamed-answer"}
        assert len(fake.models.generate_calls) == 2  # unchanged

        # Total cost: r1 ($1) + r2 ($0) + r3 ($0) + r4 ($1) + r5 ($1) + r6 ($0) = $3.00
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(3.0)

    logs = read_log_lines(Path(cfg.log_file))
    assert len(logs) == 6
    assert [entry["cost_usd"] for entry in logs] == [
        pytest.approx(1.0),
        0.0,
        0.0,
        pytest.approx(1.0),
        pytest.approx(1.0),
        0.0,
    ]
    assert [entry["cached"] for entry in logs] == [False, True, True, False, False, True]


def test_config_from_env_defaults_and_overrides(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("FIRST_MODEL", "m1")
    monkeypatch.setenv("SECOND_MODEL", "m2")
    monkeypatch.setenv("FIRST_PRICE_IN", "0.15")
    monkeypatch.setenv("FIRST_PRICE_OUT", "0.60")
    monkeypatch.setenv("SECOND_PRICE_IN", "0.05")
    monkeypatch.setenv("SECOND_PRICE_OUT", "0.20")
    monkeypatch.delenv("CACHE_SECONDS", raising=False)
    monkeypatch.setenv("LOG_FILE", "/tmp/test.jsonl")

    cfg = Config.from_env()
    assert cfg.first_model == "m1"
    assert cfg.second_model == "m2"
    assert cfg.first_price_in == 0.15
    assert cfg.first_price_out == 0.60
    assert cfg.second_price_in == 0.05
    assert cfg.second_price_out == 0.20
    assert cfg.cache_seconds == 3600.0
    assert cfg.log_file == "/tmp/test.jsonl"
    assert cfg.hedge_delay_seconds == 2.0

    monkeypatch.setenv("CACHE_SECONDS", "120")
    assert Config.from_env().cache_seconds == 120.0


def test_start_script_is_executable_and_configured():
    script = Path(__file__).resolve().parent.parent / "start.sh"
    assert script.exists()
    mode = script.stat().st_mode
    assert mode & stat.S_IXUSR, "start.sh must be executable"
    content = script.read_text(encoding="utf-8")
    assert "127.0.0.1" in content
    assert "PORT" in content
    assert "uvicorn" in content


def test_real_genai_response_types_and_metadata_only_final_chunk(tmp_path: Path):
    from google.genai import types

    async def stream(model: str, contents: str):
        async def _gen():
            yield types.GenerateContentResponse(
                candidates=[types.Candidate(content=types.Content(parts=[types.Part(text="Real ")]))]
            )
            yield types.GenerateContentResponse(
                candidates=[types.Candidate(content=types.Content(parts=[types.Part(text="SDK")]))]
            )
            # Final metadata-only chunk with text=None
            yield types.GenerateContentResponse(
                usage_metadata=types.GenerateContentResponseUsageMetadata(
                    prompt_token_count=500_000,
                    candidates_token_count=250_000,
                )
            )

        return _gen()

    fake = FakeGenAIClient(stream_handler=stream)
    cfg = make_config(tmp_path)
    app = create_app(config=cfg, client=fake)

    with TestClient(app) as client:
        with client.stream("POST", "/ask", json={"question": "sdk types", "stream": True}) as resp:
            assert resp.status_code == 200
            body = "".join(resp.iter_text())

        assert parse_sse_events(body) == [
            json.dumps({"text": "Real "}),
            json.dumps({"text": "SDK"}),
            "[DONE]",
        ]
        # (500_000 * 1.0 + 250_000 * 4.0) / 1_000_000 = 1.5
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(1.5)


def test_streaming_hedge_first_still_runs_and_wins(tmp_path: Path):
    second_started = False

    async def stream(model: str, contents: str):
        nonlocal second_started
        if model == "gemini-second":
            second_started = True

        async def _gen():
            if model == "gemini-first":
                await asyncio.sleep(0.10)
                yield SimpleNamespace(text="first-stream", usage_metadata=make_usage(1_000_000, 0))
            else:
                await asyncio.sleep(0.50)
                yield SimpleNamespace(text="second-stream", usage_metadata=make_usage(1_000_000, 0))

        return _gen()

    fake = FakeGenAIClient(stream_handler=stream)
    cfg = make_config(tmp_path, hedge_delay_seconds=0.05)
    app = create_app(config=cfg, client=fake)

    with TestClient(app) as client:
        with client.stream("POST", "/ask", json={"question": "stream first wins", "stream": True}) as resp:
            assert resp.status_code == 200
            body = "".join(resp.iter_text())

        assert parse_sse_events(body) == [json.dumps({"text": "first-stream"}), "[DONE]"]
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(1.0)

    assert second_started is True

