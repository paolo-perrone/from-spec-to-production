from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import ModelSpec, Settings, create_app


@dataclass
class FakeUsage:
    prompt_token_count: int = 0
    candidates_token_count: int = 0
    thoughts_token_count: int | None = None


@dataclass
class FakeResponse:
    text: str
    usage_metadata: FakeUsage | None = None


class FakeModels:
    def __init__(self, generate_fn=None, stream_fn=None) -> None:
        self._generate_fn = generate_fn
        self._stream_fn = stream_fn
        self.calls: list[tuple[str, str, str]] = []

    def generate_content(self, *, model: str, contents: str) -> FakeResponse:
        self.calls.append(("generate_content", model, contents))
        if self._generate_fn is None:
            return FakeResponse(
                text=f"answer from {model}: {contents}",
                usage_metadata=FakeUsage(prompt_token_count=100, candidates_token_count=50),
            )
        return self._generate_fn(model, contents)

    def generate_content_stream(self, *, model: str, contents: str):
        self.calls.append(("generate_content_stream", model, contents))
        if self._stream_fn is None:
            yield FakeResponse(text="Hello ")
            yield FakeResponse(
                text="world",
                usage_metadata=FakeUsage(prompt_token_count=100, candidates_token_count=50),
            )
            return
        yield from self._stream_fn(model, contents)


class FakeClient:
    def __init__(self, generate_fn=None, stream_fn=None) -> None:
        self.models = FakeModels(generate_fn=generate_fn, stream_fn=stream_fn)


def make_settings(
    log_file: str = "",
    cache_seconds: int = 3600,
    hedge_timeout: float = 0.05,
) -> Settings:
    return Settings(
        first_model=ModelSpec(name="gemini-first", price_in=1.0, price_out=2.0),
        second_model=ModelSpec(name="gemini-second", price_in=10.0, price_out=20.0),
        cache_seconds=cache_seconds,
        log_file=log_file,
        hedge_timeout=hedge_timeout,
    )


def parse_sse_events(body: str) -> list[str]:
    events: list[str] = []
    for block in body.strip().split("\n\n"):
        if block.startswith("data: "):
            events.append(block[len("data: ") :])
    return events


def test_ask_non_streaming_basic(tmp_path) -> None:
    log_path = tmp_path / "costs.jsonl"
    fake_client = FakeClient()
    app = create_app(
        settings=make_settings(log_file=str(log_path)),
        client_factory=lambda: fake_client,
    )
    client = TestClient(app)

    resp = client.post("/ask", json={"question": "What is 2+2?"})
    assert resp.status_code == 200
    assert resp.json() == {"answer": "answer from gemini-first: What is 2+2?"}
    assert fake_client.models.calls == [
        ("generate_content", "gemini-first", "What is 2+2?")
    ]

    # Check cost: (100 * 1.0 + 50 * 2.0) / 1_000_000 = 200 / 1_000_000 = 0.0002
    stats = client.get("/stats")
    assert stats.status_code == 200
    assert stats.json() == {"total_cost_usd": pytest.approx(0.0002)}

    lines = log_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    entry = json.loads(lines[0])
    assert entry["cost_usd"] == pytest.approx(0.0002)
    assert entry["model"] == "gemini-first"
    assert entry["cached"] is False


def test_ask_streaming_sse(tmp_path) -> None:
    log_path = tmp_path / "costs.jsonl"
    fake_client = FakeClient()
    app = create_app(
        settings=make_settings(log_file=str(log_path)),
        client_factory=lambda: fake_client,
    )
    client = TestClient(app)

    with client.stream("POST", "/ask", json={"question": "Hi", "stream": True}) as resp:
        assert resp.status_code == 200
        assert "text/event-stream" in resp.headers["content-type"]
        raw = "".join(resp.iter_text())

    events = parse_sse_events(raw)
    assert len(events) == 3
    assert json.loads(events[0]) == {"text": "Hello "}
    assert json.loads(events[1]) == {"text": "world"}
    assert events[2] == "[DONE]"

    stats = client.get("/stats").json()
    assert stats["total_cost_usd"] == pytest.approx(0.0002)

    lines = log_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["cost_usd"] == pytest.approx(0.0002)


def test_hedging_first_fails_uses_second(tmp_path) -> None:
    log_path = tmp_path / "costs.jsonl"

    def gen(model: str, contents: str) -> FakeResponse:
        if model == "gemini-first":
            raise RuntimeError("boom")
        return FakeResponse(
            text="from second",
            usage_metadata=FakeUsage(prompt_token_count=100, candidates_token_count=50),
        )

    fake_client = FakeClient(generate_fn=gen)
    app = create_app(
        settings=make_settings(log_file=str(log_path)),
        client_factory=lambda: fake_client,
    )
    client = TestClient(app)

    resp = client.post("/ask", json={"question": "fallback?"})
    assert resp.status_code == 200
    assert resp.json() == {"answer": "from second"}

    # Second model prices: (100 * 10 + 50 * 20) / 1_000_000 = 0.002
    assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.002)


def test_hedging_timeout_second_wins_first_keeps_running() -> None:
    first_finished = threading.Event()

    def gen(model: str, contents: str) -> FakeResponse:
        if model == "gemini-first":
            time.sleep(0.25)
            first_finished.set()
            return FakeResponse(
                text="late first",
                usage_metadata=FakeUsage(prompt_token_count=10, candidates_token_count=10),
            )
        return FakeResponse(
            text="fast second",
            usage_metadata=FakeUsage(prompt_token_count=10, candidates_token_count=10),
        )

    fake_client = FakeClient(generate_fn=gen)
    app = create_app(
        settings=make_settings(hedge_timeout=0.05),
        client_factory=lambda: fake_client,
    )
    client = TestClient(app)

    resp = client.post("/ask", json={"question": "race"})
    assert resp.status_code == 200
    assert resp.json() == {"answer": "fast second"}
    # Both models were called
    called_models = [c[1] for c in fake_client.models.calls]
    assert called_models == ["gemini-first", "gemini-second"]
    # First model kept running to completion
    assert first_finished.wait(timeout=1.0)


def test_hedging_timeout_first_still_wins_if_faster_than_second() -> None:
    def gen(model: str, contents: str) -> FakeResponse:
        if model == "gemini-first":
            time.sleep(0.08)
            return FakeResponse(
                text="first still won",
                usage_metadata=FakeUsage(prompt_token_count=100, candidates_token_count=50),
            )
        time.sleep(0.25)
        return FakeResponse(
            text="slow second",
            usage_metadata=FakeUsage(prompt_token_count=100, candidates_token_count=50),
        )

    fake_client = FakeClient(generate_fn=gen)
    app = create_app(
        settings=make_settings(hedge_timeout=0.03),
        client_factory=lambda: fake_client,
    )
    client = TestClient(app)

    resp = client.post("/ask", json={"question": "race first wins"})
    assert resp.status_code == 200
    assert resp.json() == {"answer": "first still won"}
    # First model pricing applied
    assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.0002)


def test_hedging_both_fail_returns_502() -> None:
    def gen(model: str, contents: str) -> FakeResponse:
        raise RuntimeError(f"{model} down")

    fake_client = FakeClient(generate_fn=gen)
    app = create_app(
        settings=make_settings(hedge_timeout=0.05),
        client_factory=lambda: fake_client,
    )
    client = TestClient(app)

    resp = client.post("/ask", json={"question": "fail?"})
    assert resp.status_code == 502


def test_hedging_streaming_timeout_uses_second() -> None:
    def stream_fn(model: str, contents: str):
        if model == "gemini-first":
            time.sleep(0.25)
            yield FakeResponse(text="late")
            return
        yield FakeResponse(text="fast ")
        yield FakeResponse(
            text="stream",
            usage_metadata=FakeUsage(prompt_token_count=50, candidates_token_count=50),
        )

    fake_client = FakeClient(stream_fn=stream_fn)
    app = create_app(
        settings=make_settings(hedge_timeout=0.05),
        client_factory=lambda: fake_client,
    )
    client = TestClient(app)

    with client.stream("POST", "/ask", json={"question": "race stream", "stream": True}) as resp:
        assert resp.status_code == 200
        raw = "".join(resp.iter_text())

    events = parse_sse_events(raw)
    assert [json.loads(e) for e in events[:-1]] == [{"text": "fast "}, {"text": "stream"}]
    assert events[-1] == "[DONE]"


def test_caching_prevents_second_call_and_zero_cost(tmp_path) -> None:
    log_path = tmp_path / "costs.jsonl"
    fake_client = FakeClient()
    app = create_app(
        settings=make_settings(log_file=str(log_path), cache_seconds=3600),
        client_factory=lambda: fake_client,
    )
    client = TestClient(app)

    r1 = client.post("/ask", json={"question": "cached?"})
    assert r1.status_code == 200
    assert len(fake_client.models.calls) == 1

    # Second request (non-streaming) hits cache
    r2 = client.post("/ask", json={"question": "cached?"})
    assert r2.status_code == 200
    assert r2.json() == r1.json()
    assert len(fake_client.models.calls) == 1

    # Third request (streaming) also hits cache
    with client.stream("POST", "/ask", json={"question": "cached?", "stream": True}) as r3:
        assert r3.status_code == 200
        events = parse_sse_events("".join(r3.iter_text()))
    assert json.loads(events[0]) == {"text": r1.json()["answer"]}
    assert events[1] == "[DONE]"
    assert len(fake_client.models.calls) == 1

    # Total cost is still only the first request
    assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(0.0002)

    # Log file has 3 lines, 2nd and 3rd have cost_usd == 0.0
    lines = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 3
    assert lines[0]["cost_usd"] == pytest.approx(0.0002)
    assert lines[1]["cost_usd"] == 0.0
    assert lines[1]["cached"] is True
    assert lines[2]["cost_usd"] == 0.0
    assert lines[2]["cached"] is True


def test_cache_expiration(monkeypatch) -> None:
    fake_time = [1000.0]
    monkeypatch.setattr("app.time.monotonic", lambda: fake_time[0])

    fake_client = FakeClient()
    app = create_app(
        settings=make_settings(cache_seconds=3600),
        client_factory=lambda: fake_client,
    )
    client = TestClient(app)

    client.post("/ask", json={"question": "ttl"})
    assert len(fake_client.models.calls) == 1

    fake_time[0] += 3599.0
    client.post("/ask", json={"question": "ttl"})
    assert len(fake_client.models.calls) == 1

    fake_time[0] += 2.0
    client.post("/ask", json={"question": "ttl"})
    assert len(fake_client.models.calls) == 2


def test_settings_from_env_defaults(monkeypatch) -> None:
    monkeypatch.delenv("CACHE_SECONDS", raising=False)
    monkeypatch.setenv("FIRST_MODEL", "m1")
    monkeypatch.setenv("SECOND_MODEL", "m2")
    monkeypatch.setenv("FIRST_PRICE_IN", "0.5")
    monkeypatch.setenv("FIRST_PRICE_OUT", "1.5")
    monkeypatch.setenv("SECOND_PRICE_IN", "2.5")
    monkeypatch.setenv("SECOND_PRICE_OUT", "7.5")
    monkeypatch.setenv("LOG_FILE", "/tmp/test.jsonl")

    s = Settings.from_env()
    assert s.cache_seconds == 3600
    assert s.first_model == ModelSpec("m1", 0.5, 1.5)
    assert s.second_model == ModelSpec("m2", 2.5, 7.5)
    assert s.log_file == "/tmp/test.jsonl"
