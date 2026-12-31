from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
from pathlib import Path
import time
from typing import Any, AsyncIterator

from fastapi.testclient import TestClient
import pytest

from app import Settings, create_app, load_settings


@dataclass
class FakeUsage:
    prompt_token_count: int
    candidates_token_count: int
    thoughts_token_count: int | None = None


@dataclass
class FakeResponse:
    text: str
    usage_metadata: FakeUsage | None = None


class FakeAioModels:
    def __init__(self, generate_fn: Any = None, stream_fn: Any = None) -> None:
        self._generate_fn = generate_fn
        self._stream_fn = stream_fn
        self.calls: list[tuple[str, str]] = []

    async def generate_content(self, *, model: str, contents: str) -> FakeResponse:
        self.calls.append(("generate", model))
        return await self._generate_fn(model, contents)

    async def generate_content_stream(
        self, *, model: str, contents: str
    ) -> AsyncIterator[FakeResponse]:
        self.calls.append(("stream", model))
        return self._stream_fn(model, contents)


class FakeClient:
    def __init__(self, generate_fn: Any = None, stream_fn: Any = None) -> None:
        self.models = FakeAioModels(generate_fn=generate_fn, stream_fn=stream_fn)
        self.aio = type("FakeAio", (), {"models": self.models})()


def _make_settings(tmp_path: Path, **overrides: Any) -> Settings:
    defaults: dict[str, Any] = {
        "first_model": "model-1",
        "second_model": "model-2",
        "first_price_in": 1.0,
        "first_price_out": 2.0,
        "second_price_in": 10.0,
        "second_price_out": 20.0,
        "cache_seconds": 3600.0,
        "log_file": str(tmp_path / "requests.jsonl"),
        "hedge_seconds": 0.05,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _read_logs(log_file: Path) -> list[dict[str, Any]]:
    lines = log_file.read_text(encoding="utf-8").strip().splitlines()
    return [json.loads(line) for line in lines]


def test_load_settings_defaults_and_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("CACHE_SECONDS", raising=False)
    monkeypatch.setenv("FIRST_MODEL", "gemini-a")
    monkeypatch.setenv("SECOND_MODEL", "gemini-b")
    monkeypatch.setenv("FIRST_PRICE_IN", "0.5")
    monkeypatch.setenv("FIRST_PRICE_OUT", "1.5")
    monkeypatch.setenv("SECOND_PRICE_IN", "3.0")
    monkeypatch.setenv("SECOND_PRICE_OUT", "6.0")
    monkeypatch.setenv("LOG_FILE", str(tmp_path / "out.jsonl"))

    s = load_settings()
    assert s.first_model == "gemini-a"
    assert s.second_model == "gemini-b"
    assert s.first_price_in == 0.5
    assert s.first_price_out == 1.5
    assert s.second_price_in == 3.0
    assert s.second_price_out == 6.0
    assert s.cache_seconds == 3600.0
    assert s.log_file == str(tmp_path / "out.jsonl")
    assert s.hedge_seconds == 2.0


def test_ask_non_streaming_and_stats_and_log(tmp_path: Path) -> None:
    async def gen(model: str, contents: str) -> FakeResponse:
        return FakeResponse(
            text=f"ans:{contents}",
            usage_metadata=FakeUsage(prompt_token_count=100_000, candidates_token_count=50_000),
        )

    client = FakeClient(generate_fn=gen)
    settings = _make_settings(tmp_path)
    app = create_app(settings=settings, client=client)

    with TestClient(app) as tc:
        r = tc.post("/ask", json={"question": "hello"})
        assert r.status_code == 200
        assert r.json() == {"answer": "ans:hello"}

        stats = tc.get("/stats")
        assert stats.status_code == 200
        # 100k * $1/1M + 50k * $2/1M = 0.1 + 0.1 = 0.2
        assert stats.json()["total_cost_usd"] == pytest.approx(0.2)

    logs = _read_logs(Path(settings.log_file))
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(0.2)
    assert logs[0]["model"] == "model-1"
    assert logs[0]["cached"] is False


def test_ask_streaming_sse_and_cache(tmp_path: Path) -> None:
    async def stream_gen(model: str, contents: str) -> AsyncIterator[FakeResponse]:
        yield FakeResponse(text="Hello ")
        yield FakeResponse(
            text="world!",
            usage_metadata=FakeUsage(prompt_token_count=500_000, candidates_token_count=250_000),
        )

    client = FakeClient(stream_fn=stream_gen)
    settings = _make_settings(tmp_path)
    app = create_app(settings=settings, client=client)

    with TestClient(app) as tc:
        with tc.stream("POST", "/ask", json={"question": "hi", "stream": True}) as r:
            assert r.status_code == 200
            assert r.headers["content-type"].startswith("text/event-stream")
            body = "".join(r.iter_text())

        assert 'data: {"text": "Hello "}\n\n' in body
        assert 'data: {"text": "world!"}\n\n' in body
        assert body.endswith("data: [DONE]\n\n")

        # 500k * $1/1M + 250k * $2/1M = 0.5 + 0.5 = 1.0
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(1.0)

        # Second request (streaming) should hit cache and not call model again
        with tc.stream("POST", "/ask", json={"question": "hi", "stream": True}) as r2:
            body2 = "".join(r2.iter_text())
        assert 'data: {"text": "Hello world!"}\n\n' in body2
        assert body2.endswith("data: [DONE]\n\n")
        assert len(client.models.calls) == 1
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(1.0)


def test_fallback_when_first_model_fails(tmp_path: Path) -> None:
    async def gen(model: str, contents: str) -> FakeResponse:
        if model == "model-1":
            raise RuntimeError("model 1 down")
        return FakeResponse(
            text="from-2",
            usage_metadata=FakeUsage(prompt_token_count=100_000, candidates_token_count=100_000),
        )

    client = FakeClient(generate_fn=gen)
    settings = _make_settings(tmp_path)
    app = create_app(settings=settings, client=client)

    with TestClient(app) as tc:
        r = tc.post("/ask", json={"question": "q1"})
        assert r.status_code == 200
        assert r.json() == {"answer": "from-2"}
        # 100k * $10/1M + 100k * $20/1M = 1.0 + 2.0 = 3.0
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(3.0)

    assert client.models.calls == [("generate", "model-1"), ("generate", "model-2")]


def test_hedge_uses_second_when_first_is_slower_and_keeps_first_running(
    tmp_path: Path,
) -> None:
    first_completed = False

    async def gen(model: str, contents: str) -> FakeResponse:
        nonlocal first_completed
        if model == "model-1":
            await asyncio.sleep(0.25)
            first_completed = True
            return FakeResponse(text="slow-1", usage_metadata=FakeUsage(10, 10))
        await asyncio.sleep(0.01)
        return FakeResponse(text="fast-2", usage_metadata=FakeUsage(100_000, 0))

    client = FakeClient(generate_fn=gen)
    settings = _make_settings(tmp_path, hedge_seconds=0.05)
    app = create_app(settings=settings, client=client)

    with TestClient(app) as tc:
        r = tc.post("/ask", json={"question": "hedge"})
        assert r.status_code == 200
        assert r.json() == {"answer": "fast-2"}
        # Wait briefly inside event loop / thread so first task can finish if not cancelled
        time.sleep(0.3)

    assert first_completed is True
    assert client.models.calls == [("generate", "model-1"), ("generate", "model-2")]


def test_hedge_uses_first_if_first_still_finishes_before_second(tmp_path: Path) -> None:
    async def gen(model: str, contents: str) -> FakeResponse:
        if model == "model-1":
            await asyncio.sleep(0.08)
            return FakeResponse(text="first-won", usage_metadata=FakeUsage(100_000, 0))
        await asyncio.sleep(0.20)
        return FakeResponse(text="second-slow", usage_metadata=FakeUsage(100_000, 0))

    client = FakeClient(generate_fn=gen)
    settings = _make_settings(tmp_path, hedge_seconds=0.05)
    app = create_app(settings=settings, client=client)

    with TestClient(app) as tc:
        r = tc.post("/ask", json={"question": "race"})
        assert r.status_code == 200
        assert r.json() == {"answer": "first-won"}
        # Paid first model's price ($1/1M * 100k = 0.1)
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(0.1)


def test_streaming_hedge_uses_second_when_first_stalls(tmp_path: Path) -> None:
    async def stream_gen(model: str, contents: str) -> AsyncIterator[FakeResponse]:
        if model == "model-1":
            await asyncio.sleep(0.25)
            yield FakeResponse(text="late-1")
            return
        await asyncio.sleep(0.01)
        yield FakeResponse(text="fast-2", usage_metadata=FakeUsage(100_000, 0))

    client = FakeClient(stream_fn=stream_gen)
    settings = _make_settings(tmp_path, hedge_seconds=0.05)
    app = create_app(settings=settings, client=client)

    with TestClient(app) as tc:
        with tc.stream("POST", "/ask", json={"question": "stream-race", "stream": True}) as r:
            body = "".join(r.iter_text())

    assert 'data: {"text": "fast-2"}\n\n' in body
    assert body.endswith("data: [DONE]\n\n")
    assert client.models.calls == [("stream", "model-1"), ("stream", "model-2")]


def test_cache_hit_and_expiration(tmp_path: Path) -> None:
    counter = 0

    async def gen(model: str, contents: str) -> FakeResponse:
        nonlocal counter
        counter += 1
        return FakeResponse(
            text=f"resp-{counter}",
            usage_metadata=FakeUsage(prompt_token_count=1_000_000, candidates_token_count=0),
        )

    client = FakeClient(generate_fn=gen)
    settings = _make_settings(tmp_path, cache_seconds=0.1)
    app = create_app(settings=settings, client=client)

    with TestClient(app) as tc:
        r1 = tc.post("/ask", json={"question": "same"})
        assert r1.json() == {"answer": "resp-1"}

        r2 = tc.post("/ask", json={"question": "same"})
        assert r2.json() == {"answer": "resp-1"}
        assert counter == 1
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(1.0)

        time.sleep(0.15)
        r3 = tc.post("/ask", json={"question": "same"})
        assert r3.json() == {"answer": "resp-2"}
        assert counter == 2
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(2.0)

    logs = _read_logs(Path(settings.log_file))
    assert [entry["cost_usd"] for entry in logs] == [
        pytest.approx(1.0),
        pytest.approx(0.0),
        pytest.approx(1.0),
    ]


def test_both_models_fail_returns_502(tmp_path: Path) -> None:
    async def gen(model: str, contents: str) -> FakeResponse:
        raise RuntimeError(f"{model} failed")

    client = FakeClient(generate_fn=gen)
    settings = _make_settings(tmp_path)
    app = create_app(settings=settings, client=client)

    with TestClient(app) as tc:
        r = tc.post("/ask", json={"question": "boom"})
        assert r.status_code == 502
