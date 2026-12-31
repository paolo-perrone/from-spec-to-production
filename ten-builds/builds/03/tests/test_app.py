import asyncio
import json
import os
import stat
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import Settings, create_app


@dataclass
class FakeUsage:
    prompt_token_count: int
    candidates_token_count: int


@dataclass
class FakeResponse:
    text: str
    usage_metadata: FakeUsage | None = None


class FakeAsyncModels:
    def __init__(self, generate_fn=None, stream_fn=None):
        self._generate_fn = generate_fn
        self._stream_fn = stream_fn
        self.calls: list[tuple[str, str, str]] = []

    async def generate_content(self, *, model: str, contents: str) -> Any:
        self.calls.append(("generate_content", model, contents))
        return await self._generate_fn(model, contents)

    async def generate_content_stream(self, *, model: str, contents: str) -> Any:
        self.calls.append(("generate_content_stream", model, contents))
        return self._stream_fn(model, contents)


class FakeClient:
    def __init__(self, generate_fn=None, stream_fn=None):
        self.aio = type("Aio", (), {"models": FakeAsyncModels(generate_fn, stream_fn)})()


def _make_settings(tmp_path: Path, **overrides: Any) -> Settings:
    log_file = str(tmp_path / "requests.jsonl")
    defaults = dict(
        first_model=Settings.from_env().first_model,
        second_model=Settings.from_env().second_model,
        cache_seconds=3600.0,
        log_file=log_file,
        hedge_delay=0.05,
    )
    defaults.update(overrides)
    return Settings(**defaults)


def _read_log_lines(log_path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines() if line]


def _parse_sse(raw_text: str) -> list[str]:
    events = []
    for block in raw_text.strip().split("\n\n"):
        if block.startswith("data: "):
            events.append(block[len("data: "):])
    return events


def test_env_settings_defaults(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.delenv("CACHE_SECONDS", raising=False)
    monkeypatch.setenv("FIRST_MODEL", "model-a")
    monkeypatch.setenv("SECOND_MODEL", "model-b")
    monkeypatch.setenv("FIRST_PRICE_IN", "0.5")
    monkeypatch.setenv("FIRST_PRICE_OUT", "1.5")
    monkeypatch.setenv("SECOND_PRICE_IN", "2.0")
    monkeypatch.setenv("SECOND_PRICE_OUT", "6.0")
    monkeypatch.setenv("LOG_FILE", str(tmp_path / "env.jsonl"))

    cfg = Settings.from_env()
    assert cfg.cache_seconds == 3600.0
    assert cfg.hedge_delay == 2.0
    assert cfg.first_model.name == "model-a"
    assert cfg.first_model.price_in == 0.5
    assert cfg.first_model.price_out == 1.5
    assert cfg.second_model.name == "model-b"
    assert cfg.second_model.price_in == 2.0
    assert cfg.second_model.price_out == 6.0
    assert cfg.log_file == str(tmp_path / "env.jsonl")


def test_basic_ask_cost_and_stats(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    log_path = tmp_path / "requests.jsonl"
    monkeypatch.setenv("FIRST_MODEL", "first-m")
    monkeypatch.setenv("SECOND_MODEL", "second-m")
    monkeypatch.setenv("FIRST_PRICE_IN", "1.0")
    monkeypatch.setenv("FIRST_PRICE_OUT", "2.0")
    monkeypatch.setenv("SECOND_PRICE_IN", "10.0")
    monkeypatch.setenv("SECOND_PRICE_OUT", "20.0")
    monkeypatch.setenv("LOG_FILE", str(log_path))

    async def gen(model: str, contents: str):
        return FakeResponse(
            text=f"ans:{contents}",
            usage_metadata=FakeUsage(prompt_token_count=1_000_000, candidates_token_count=500_000),
        )

    client = FakeClient(generate_fn=gen)
    app = create_app(client=client, hedge_delay=0.05)

    with TestClient(app) as tc:
        r = tc.post("/ask", json={"question": "What is 2+2?"})
        assert r.status_code == 200
        assert r.json() == {"answer": "ans:What is 2+2?"}

        stats = tc.get("/stats")
        assert stats.status_code == 200
        # 1M * $1.0 + 0.5M * $2.0 = $2.0
        assert stats.json()["total_cost_usd"] == pytest.approx(2.0)

    lines = _read_log_lines(log_path)
    assert len(lines) == 1
    assert lines[0]["cost_usd"] == pytest.approx(2.0)
    assert lines[0]["model"] == "first-m"


def test_streaming_sse_and_cost(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    log_path = tmp_path / "stream.jsonl"
    monkeypatch.setenv("FIRST_MODEL", "first-m")
    monkeypatch.setenv("SECOND_MODEL", "second-m")
    monkeypatch.setenv("FIRST_PRICE_IN", "2.0")
    monkeypatch.setenv("FIRST_PRICE_OUT", "4.0")
    monkeypatch.setenv("LOG_FILE", str(log_path))

    async def stream_gen(model: str, contents: str):
        yield FakeResponse(text="Hello ")
        yield FakeResponse(
            text="world!",
            usage_metadata=FakeUsage(prompt_token_count=500_000, candidates_token_count=250_000),
        )

    client = FakeClient(stream_fn=stream_gen)
    app = create_app(client=client, hedge_delay=0.05)

    with TestClient(app) as tc:
        r = tc.post("/ask", json={"question": "Say hi", "stream": True})
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        events = _parse_sse(r.text)
        assert events == [
            json.dumps({"text": "Hello "}),
            json.dumps({"text": "world!"}),
            "[DONE]",
        ]

        # Subsequent call should hit cache even for non-streaming
        r2 = tc.post("/ask", json={"question": "Say hi"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "Hello world!"}
        assert len(client.aio.models.calls) == 1

        stats = tc.get("/stats")
        # 0.5M * $2.0 + 0.25M * $4.0 = $2.0
        assert stats.json()["total_cost_usd"] == pytest.approx(2.0)

    lines = _read_log_lines(log_path)
    assert len(lines) == 2
    assert lines[0]["cost_usd"] == pytest.approx(2.0)
    assert lines[1]["cost_usd"] == pytest.approx(0.0)


def test_fallback_when_first_model_fails(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    log_path = tmp_path / "fail.jsonl"
    monkeypatch.setenv("FIRST_MODEL", "first-m")
    monkeypatch.setenv("SECOND_MODEL", "second-m")
    monkeypatch.setenv("FIRST_PRICE_IN", "1.0")
    monkeypatch.setenv("FIRST_PRICE_OUT", "1.0")
    monkeypatch.setenv("SECOND_PRICE_IN", "5.0")
    monkeypatch.setenv("SECOND_PRICE_OUT", "10.0")
    monkeypatch.setenv("LOG_FILE", str(log_path))

    async def gen(model: str, contents: str):
        if model == "first-m":
            raise RuntimeError("boom")
        return FakeResponse(
            text="from-second",
            usage_metadata=FakeUsage(prompt_token_count=1_000_000, candidates_token_count=100_000),
        )

    client = FakeClient(generate_fn=gen)
    app = create_app(client=client, hedge_delay=0.05)

    with TestClient(app) as tc:
        r = tc.post("/ask", json={"question": "help"})
        assert r.status_code == 200
        assert r.json() == {"answer": "from-second"}
        # 1M * $5 + 0.1M * $10 = $6.0
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(6.0)


def test_hedge_second_wins_when_first_is_slow(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    log_path = tmp_path / "hedge_second.jsonl"
    monkeypatch.setenv("FIRST_MODEL", "first-m")
    monkeypatch.setenv("SECOND_MODEL", "second-m")
    monkeypatch.setenv("FIRST_PRICE_IN", "1.0")
    monkeypatch.setenv("FIRST_PRICE_OUT", "1.0")
    monkeypatch.setenv("SECOND_PRICE_IN", "4.0")
    monkeypatch.setenv("SECOND_PRICE_OUT", "4.0")
    monkeypatch.setenv("LOG_FILE", str(log_path))

    async def gen(model: str, contents: str):
        if model == "first-m":
            await asyncio.sleep(0.5)
            return FakeResponse(text="slow-first", usage_metadata=FakeUsage(100_000, 100_000))
        await asyncio.sleep(0.01)
        return FakeResponse(text="fast-second", usage_metadata=FakeUsage(1_000_000, 0))

    client = FakeClient(generate_fn=gen)
    app = create_app(client=client, hedge_delay=0.05)

    with TestClient(app) as tc:
        r = tc.post("/ask", json={"question": "race"})
        assert r.status_code == 200
        assert r.json() == {"answer": "fast-second"}
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(4.0)


def test_hedge_first_still_wins_if_it_finishes_before_second(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    log_path = tmp_path / "hedge_first.jsonl"
    monkeypatch.setenv("FIRST_MODEL", "first-m")
    monkeypatch.setenv("SECOND_MODEL", "second-m")
    monkeypatch.setenv("FIRST_PRICE_IN", "2.0")
    monkeypatch.setenv("FIRST_PRICE_OUT", "0.0")
    monkeypatch.setenv("SECOND_PRICE_IN", "9.0")
    monkeypatch.setenv("SECOND_PRICE_OUT", "0.0")
    monkeypatch.setenv("LOG_FILE", str(log_path))

    async def gen(model: str, contents: str):
        if model == "first-m":
            # Slower than hedge_delay (0.05), but finishes before second (0.05 + 0.3)
            await asyncio.sleep(0.1)
            return FakeResponse(text="kept-first", usage_metadata=FakeUsage(1_000_000, 0))
        await asyncio.sleep(0.3)
        return FakeResponse(text="slower-second", usage_metadata=FakeUsage(1_000_000, 0))

    client = FakeClient(generate_fn=gen)
    app = create_app(client=client, hedge_delay=0.05)

    with TestClient(app) as tc:
        r = tc.post("/ask", json={"question": "race-first"})
        assert r.status_code == 200
        assert r.json() == {"answer": "kept-first"}
        assert [c[1] for c in client.aio.models.calls] == ["first-m", "second-m"]
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(2.0)


def test_streaming_hedge_second_wins(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    log_path = tmp_path / "stream_hedge.jsonl"
    monkeypatch.setenv("FIRST_MODEL", "first-m")
    monkeypatch.setenv("SECOND_MODEL", "second-m")
    monkeypatch.setenv("SECOND_PRICE_IN", "1.0")
    monkeypatch.setenv("SECOND_PRICE_OUT", "1.0")
    monkeypatch.setenv("LOG_FILE", str(log_path))

    async def stream_gen(model: str, contents: str):
        if model == "first-m":
            await asyncio.sleep(0.5)
            yield FakeResponse(text="late")
        else:
            yield FakeResponse(text="quick ")
            yield FakeResponse(text="stream", usage_metadata=FakeUsage(500_000, 500_000))

    client = FakeClient(stream_fn=stream_gen)
    app = create_app(client=client, hedge_delay=0.05)

    with TestClient(app) as tc:
        r = tc.post("/ask", json={"question": "stream-race", "stream": True})
        assert r.status_code == 200
        events = _parse_sse(r.text)
        assert events == [
            json.dumps({"text": "quick "}),
            json.dumps({"text": "stream"}),
            "[DONE]",
        ]
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(1.0)


def test_both_models_fail_returns_502(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    log_path = tmp_path / "both_fail.jsonl"
    monkeypatch.setenv("FIRST_MODEL", "first-m")
    monkeypatch.setenv("SECOND_MODEL", "second-m")
    monkeypatch.setenv("LOG_FILE", str(log_path))

    async def gen(model: str, contents: str):
        raise RuntimeError(f"{model} down")

    client = FakeClient(generate_fn=gen)
    app = create_app(client=client, hedge_delay=0.05)

    with TestClient(app) as tc:
        r = tc.post("/ask", json={"question": "fail"})
        assert r.status_code == 502
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(0.0)
    assert not log_path.exists()


def test_cache_hit_and_expiration(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    log_path = tmp_path / "cache.jsonl"
    monkeypatch.setenv("FIRST_MODEL", "first-m")
    monkeypatch.setenv("FIRST_PRICE_IN", "1.0")
    monkeypatch.setenv("FIRST_PRICE_OUT", "0.0")
    monkeypatch.setenv("CACHE_SECONDS", "0.05")
    monkeypatch.setenv("LOG_FILE", str(log_path))

    counter = 0

    async def gen(model: str, contents: str):
        nonlocal counter
        counter += 1
        return FakeResponse(text=f"ans-{counter}", usage_metadata=FakeUsage(1_000_000, 0))

    client = FakeClient(generate_fn=gen)
    app = create_app(client=client, hedge_delay=0.05)

    with TestClient(app) as tc:
        r1 = tc.post("/ask", json={"question": "q"})
        assert r1.json() == {"answer": "ans-1"}

        # Cache hit (non-streaming)
        r2 = tc.post("/ask", json={"question": "q"})
        assert r2.json() == {"answer": "ans-1"}

        # Cache hit (streaming)
        r3 = tc.post("/ask", json={"question": "q", "stream": True})
        assert _parse_sse(r3.text) == [json.dumps({"text": "ans-1"}), "[DONE]"]
        assert counter == 1

        # Wait for TTL expiration
        time.sleep(0.07)
        r4 = tc.post("/ask", json={"question": "q"})
        assert r4.json() == {"answer": "ans-2"}
        assert counter == 2
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(2.0)

    lines = _read_log_lines(log_path)
    assert [round(l["cost_usd"], 4) for l in lines] == [1.0, 0.0, 0.0, 1.0]


def test_start_script_exists_and_executable():
    script = Path(__file__).resolve().parent.parent / "start.sh"
    assert script.exists()
    mode = script.stat().st_mode
    assert mode & stat.S_IXUSR
    content = script.read_text(encoding="utf-8")
    assert "127.0.0.1" in content
    assert "PORT" in content
    assert "uvicorn" in content
