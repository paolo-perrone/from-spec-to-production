from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
from pathlib import Path
import sys
from typing import Any

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import Settings, create_app


@dataclass
class FakeUsage:
    prompt_token_count: int | None = None
    candidates_token_count: int | None = None
    thoughts_token_count: int | None = None


@dataclass
class FakeResponse:
    text: str | None = None
    usage_metadata: FakeUsage | None = None


class FakeAsyncModels:
    def __init__(self, generate_fn: Any = None, stream_fn: Any = None) -> None:
        self._generate_fn = generate_fn
        self._stream_fn = stream_fn
        self.calls: list[tuple[str, str, str]] = []

    async def generate_content(self, *, model: str, contents: str) -> FakeResponse:
        self.calls.append(("generate", model, contents))
        return await self._generate_fn(model, contents)

    async def generate_content_stream(self, *, model: str, contents: str) -> Any:
        self.calls.append(("stream", model, contents))
        return self._stream_fn(model, contents)


class FakeClient:
    def __init__(self, generate_fn: Any = None, stream_fn: Any = None) -> None:
        self.aio = type("Aio", (), {"models": FakeAsyncModels(generate_fn, stream_fn)})()


def _make_settings(
    tmp_path: Path,
    *,
    cache_seconds: float = 3600.0,
    hedge_delay_seconds: float = 0.05,
) -> Settings:
    return Settings(
        first_model="model-first",
        second_model="model-second",
        first_price_in=1.0,
        first_price_out=2.0,
        second_price_in=10.0,
        second_price_out=20.0,
        cache_seconds=cache_seconds,
        log_file=str(tmp_path / "cost.jsonl"),
        hedge_delay_seconds=hedge_delay_seconds,
    )


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    return [json.loads(line) for line in lines]


def test_ask_non_stream_uses_first_model_and_logs_cost(tmp_path: Path) -> None:
    async def gen(model: str, contents: str) -> FakeResponse:
        return FakeResponse(
            text=f"ans:{model}:{contents}",
            usage_metadata=FakeUsage(prompt_token_count=1000, candidates_token_count=500),
        )

    fake_client = FakeClient(generate_fn=gen)
    settings = _make_settings(tmp_path)
    app = create_app(settings=settings, client_factory=lambda: fake_client)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "What is 2+2?"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "ans:model-first:What is 2+2?"}

        stats = client.get("/stats")
        assert stats.status_code == 200
        # 1000 * 1.0 / 1e6 + 500 * 2.0 / 1e6 = 0.001 + 0.001 = 0.002
        assert stats.json()["total_cost_usd"] == 0.002

    entries = _read_jsonl(Path(settings.log_file))
    assert len(entries) == 1
    assert entries[0]["cost_usd"] == 0.002
    assert entries[0]["model"] == "model-first"
    assert len(fake_client.aio.models.calls) == 1


def test_ask_stream_sse_format_and_caches(tmp_path: Path) -> None:
    async def stream_gen(model: str, contents: str):
        yield FakeResponse(text="Hello ")
        yield FakeResponse(
            text="world",
            usage_metadata=FakeUsage(prompt_token_count=500, candidates_token_count=250),
        )

    fake_client = FakeClient(stream_fn=stream_gen)
    settings = _make_settings(tmp_path)
    app = create_app(settings=settings, client_factory=lambda: fake_client)

    with TestClient(app) as client:
        with client.stream("POST", "/ask", json={"question": "hi", "stream": True}) as resp:
            assert resp.status_code == 200
            assert "text/event-stream" in resp.headers["content-type"]
            raw = resp.read().decode("utf-8")

        assert raw == 'data: {"text": "Hello "}\n\ndata: {"text": "world"}\n\ndata: [DONE]\n\n'

        # Second call with same question should hit cache, even non-streaming
        resp2 = client.post("/ask", json={"question": "hi"})
        assert resp2.status_code == 200
        assert resp2.json() == {"answer": "Hello world"}

        # Streaming call on cached question should also return SSE without calling Gemini
        with client.stream("POST", "/ask", json={"question": "hi", "stream": True}) as resp3:
            assert resp3.status_code == 200
            raw3 = resp3.read().decode("utf-8")
        assert raw3 == 'data: {"text": "Hello world"}\n\ndata: [DONE]\n\n'

        # Cost: 500*1/1e6 + 250*2/1e6 = 0.001
        stats = client.get("/stats")
        assert stats.json()["total_cost_usd"] == 0.001

    assert len(fake_client.aio.models.calls) == 1
    entries = _read_jsonl(Path(settings.log_file))
    assert [e["cost_usd"] for e in entries] == [0.001, 0.0, 0.0]


def test_hedge_falls_back_immediately_when_first_fails(tmp_path: Path) -> None:
    async def gen(model: str, contents: str) -> FakeResponse:
        if model == "model-first":
            raise RuntimeError("boom")
        return FakeResponse(
            text="from-second",
            usage_metadata=FakeUsage(prompt_token_count=100, candidates_token_count=100),
        )

    fake_client = FakeClient(generate_fn=gen)
    # Use a long hedge delay to prove failure triggers second immediately without waiting 10s
    settings = _make_settings(tmp_path, hedge_delay_seconds=10.0)
    app = create_app(settings=settings, client_factory=lambda: fake_client)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "fallback?"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "from-second"}
        # 100*10/1e6 + 100*20/1e6 = 0.003
        assert client.get("/stats").json()["total_cost_usd"] == 0.003


def test_hedge_timeout_starts_second_and_uses_whichever_answers_first(tmp_path: Path) -> None:
    first_completed = False
    first_cancelled = False

    async def gen_second_wins(model: str, contents: str) -> FakeResponse:
        nonlocal first_completed, first_cancelled
        if model == "model-first":
            try:
                await asyncio.sleep(0.15)
                first_completed = True
                return FakeResponse(text="first-late", usage_metadata=FakeUsage(10, 10))
            except asyncio.CancelledError:
                first_cancelled = True
                raise
        await asyncio.sleep(0.02)
        return FakeResponse(text="second-fast", usage_metadata=FakeUsage(100, 50))

    fake_client = FakeClient(generate_fn=gen_second_wins)
    settings = _make_settings(tmp_path, hedge_delay_seconds=0.05)
    app = create_app(settings=settings, client_factory=lambda: fake_client)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "race1"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "second-fast"}
        assert not first_cancelled
        import time
        time.sleep(0.2)
        assert first_completed
        assert not first_cancelled
    assert [c[1] for c in fake_client.aio.models.calls] == ["model-first", "model-second"]


def test_hedge_timeout_first_can_still_win_after_second_starts(tmp_path: Path) -> None:
    async def gen_first_wins(model: str, contents: str) -> FakeResponse:
        if model == "model-first":
            await asyncio.sleep(0.08)
            return FakeResponse(text="first-still-won", usage_metadata=FakeUsage(100, 100))
        await asyncio.sleep(0.3)
        return FakeResponse(text="second-slower", usage_metadata=FakeUsage(100, 100))

    fake_client = FakeClient(generate_fn=gen_first_wins)
    settings = _make_settings(tmp_path, hedge_delay_seconds=0.03)
    app = create_app(settings=settings, client_factory=lambda: fake_client)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "race2"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "first-still-won"}

    assert [c[1] for c in fake_client.aio.models.calls] == ["model-first", "model-second"]


def test_stream_hedge_uses_second_when_first_slow(tmp_path: Path) -> None:
    async def stream_gen(model: str, contents: str):
        if model == "model-first":
            await asyncio.sleep(0.3)
            yield FakeResponse(text="late-first")
        else:
            await asyncio.sleep(0.01)
            yield FakeResponse(text="fast-")
            yield FakeResponse(
                text="second",
                usage_metadata=FakeUsage(prompt_token_count=100, candidates_token_count=100),
            )

    fake_client = FakeClient(stream_fn=stream_gen)
    settings = _make_settings(tmp_path, hedge_delay_seconds=0.04)
    app = create_app(settings=settings, client_factory=lambda: fake_client)

    with TestClient(app) as client:
        with client.stream("POST", "/ask", json={"question": "stream-race", "stream": True}) as resp:
            assert resp.status_code == 200
            raw = resp.read().decode("utf-8")

    assert raw == 'data: {"text": "fast-"}\n\ndata: {"text": "second"}\n\ndata: [DONE]\n\n'
    assert [c[1] for c in fake_client.aio.models.calls] == ["model-first", "model-second"]


def test_cache_expiration(tmp_path: Path, monkeypatch: Any) -> None:
    now = [1000.0]
    monkeypatch.setattr("app.time.monotonic", lambda: now[0])

    counter = [0]

    async def gen(model: str, contents: str) -> FakeResponse:
        counter[0] += 1
        return FakeResponse(
            text=f"ans-{counter[0]}",
            usage_metadata=FakeUsage(prompt_token_count=1000, candidates_token_count=0),
        )

    fake_client = FakeClient(generate_fn=gen)
    settings = _make_settings(tmp_path, cache_seconds=60.0)
    app = create_app(settings=settings, client_factory=lambda: fake_client)

    with TestClient(app) as client:
        assert client.post("/ask", json={"question": "q"}).json()["answer"] == "ans-1"
        now[0] += 30.0
        assert client.post("/ask", json={"question": "q"}).json()["answer"] == "ans-1"
        now[0] += 31.0  # total +61s -> expired
        assert client.post("/ask", json={"question": "q"}).json()["answer"] == "ans-2"
        assert client.get("/stats").json()["total_cost_usd"] == 0.002


def test_both_models_fail_returns_502(tmp_path: Path) -> None:
    async def gen(model: str, contents: str) -> FakeResponse:
        raise RuntimeError(f"{model} down")

    fake_client = FakeClient(generate_fn=gen)
    settings = _make_settings(tmp_path)
    app = create_app(settings=settings, client_factory=lambda: fake_client)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "fail?"})
        assert resp.status_code == 502


def test_settings_from_env_defaults_and_overrides(monkeypatch: Any) -> None:
    monkeypatch.delenv("CACHE_SECONDS", raising=False)
    monkeypatch.setenv("FIRST_MODEL", "m1")
    monkeypatch.setenv("SECOND_MODEL", "m2")
    monkeypatch.setenv("FIRST_PRICE_IN", "0.5")
    monkeypatch.setenv("FIRST_PRICE_OUT", "1.5")
    monkeypatch.setenv("SECOND_PRICE_IN", "2.5")
    monkeypatch.setenv("SECOND_PRICE_OUT", "3.5")
    monkeypatch.setenv("LOG_FILE", "/tmp/my.jsonl")

    s = Settings.from_env()
    assert s.first_model == "m1"
    assert s.second_model == "m2"
    assert s.first_price_in == 0.5
    assert s.first_price_out == 1.5
    assert s.second_price_in == 2.5
    assert s.second_price_out == 3.5
    assert s.cache_seconds == 3600.0
    assert s.hedge_delay_seconds == 2.0
    assert s.log_file == "/tmp/my.jsonl"

    monkeypatch.setenv("CACHE_SECONDS", "120")
    assert Settings.from_env().cache_seconds == 120.0
