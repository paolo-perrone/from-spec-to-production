from __future__ import annotations

import json
import threading
import time
from types import SimpleNamespace
from typing import Any

from fastapi.testclient import TestClient

from app import Config, create_app


def make_usage(prompt_tokens: int, candidate_tokens: int) -> SimpleNamespace:
    return SimpleNamespace(
        prompt_token_count=prompt_tokens,
        candidates_token_count=candidate_tokens,
    )


def make_response(text: str, prompt_tokens: int = 100, candidate_tokens: int = 50) -> SimpleNamespace:
    return SimpleNamespace(
        text=text,
        usage_metadata=make_usage(prompt_tokens, candidate_tokens),
    )


def make_config(tmp_path: Any, **overrides: Any) -> Config:
    defaults = dict(
        first_model="gemini-first",
        second_model="gemini-second",
        first_price_in=1.0,
        first_price_out=2.0,
        second_price_in=10.0,
        second_price_out=20.0,
        cache_seconds=3600.0,
        log_file=str(tmp_path / "requests.jsonl"),
        hedge_delay_seconds=0.1,
    )
    defaults.update(overrides)
    return Config(**defaults)


def parse_sse_events(raw_text: str) -> list[str]:
    events: list[str] = []
    for block in raw_text.strip().split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data: "):
                events.append(line[len("data: "):])
    return events


def read_log_lines(log_file: str) -> list[dict[str, Any]]:
    with open(log_file, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def test_config_from_env_defaults(monkeypatch: Any) -> None:
    monkeypatch.delenv("CACHE_SECONDS", raising=False)
    monkeypatch.setenv("FIRST_MODEL", "m1")
    monkeypatch.setenv("SECOND_MODEL", "m2")
    monkeypatch.setenv("FIRST_PRICE_IN", "0.5")
    monkeypatch.setenv("FIRST_PRICE_OUT", "1.5")
    monkeypatch.setenv("SECOND_PRICE_IN", "2.5")
    monkeypatch.setenv("SECOND_PRICE_OUT", "3.5")
    monkeypatch.setenv("LOG_FILE", "/tmp/test.jsonl")

    cfg = Config.from_env()
    assert cfg.first_model == "m1"
    assert cfg.second_model == "m2"
    assert cfg.first_price_in == 0.5
    assert cfg.first_price_out == 1.5
    assert cfg.second_price_in == 2.5
    assert cfg.second_price_out == 3.5
    assert cfg.cache_seconds == 3600.0
    assert cfg.log_file == "/tmp/test.jsonl"
    assert cfg.hedge_delay_seconds == 2.0


def test_ask_non_streaming_and_stats(tmp_path: Any) -> None:
    calls: list[tuple[str, str]] = []

    class FakeModels:
        def generate_content(self, *, model: str, contents: str) -> SimpleNamespace:
            calls.append((model, contents))
            return make_response("Paris", prompt_tokens=1_000_000, candidate_tokens=500_000)

    client = SimpleNamespace(models=FakeModels())
    cfg = make_config(tmp_path)
    app = create_app(config=cfg, client=client)

    with TestClient(app) as tc:
        resp = tc.post("/ask", json={"question": "Capital of France?"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "Paris"}

        stats = tc.get("/stats")
        assert stats.status_code == 200
        # 1M * $1.0 + 0.5M * $2.0 = $2.0
        assert stats.json()["total_cost_usd"] == 2.0

    assert calls == [("gemini-first", "Capital of France?")]
    logs = read_log_lines(cfg.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == 2.0
    assert logs[0]["model"] == "gemini-first"


def test_ask_streaming(tmp_path: Any) -> None:
    class FakeModels:
        def generate_content_stream(self, *, model: str, contents: str):
            yield SimpleNamespace(text="Hello ", usage_metadata=None)
            yield SimpleNamespace(text="world!", usage_metadata=make_usage(500_000, 250_000))

    client = SimpleNamespace(models=FakeModels())
    cfg = make_config(tmp_path)
    app = create_app(config=cfg, client=client)

    with TestClient(app) as tc:
        with tc.stream("POST", "/ask", json={"question": "Say hi", "stream": True}) as resp:
            assert resp.status_code == 200
            body = resp.read().decode("utf-8")

        events = parse_sse_events(body)
        assert events == [
            json.dumps({"text": "Hello "}),
            json.dumps({"text": "world!"}),
            "[DONE]",
        ]

        # 0.5M * $1.0 + 0.25M * $2.0 = $1.0
        stats = tc.get("/stats")
        assert stats.json()["total_cost_usd"] == 1.0

    logs = read_log_lines(cfg.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == 1.0


def test_fallback_when_first_model_fails(tmp_path: Any) -> None:
    class FakeModels:
        def generate_content(self, *, model: str, contents: str) -> SimpleNamespace:
            if model == "gemini-first":
                raise RuntimeError("boom")
            return make_response("from second", prompt_tokens=1_000_000, candidate_tokens=1_000_000)

    client = SimpleNamespace(models=FakeModels())
    cfg = make_config(tmp_path)
    app = create_app(config=cfg, client=client)

    with TestClient(app) as tc:
        resp = tc.post("/ask", json={"question": "Fallback?"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "from second"}

        # 1M * $10.0 + 1M * $20.0 = $30.0
        stats = tc.get("/stats")
        assert stats.json()["total_cost_usd"] == 30.0


def test_hedged_second_wins_and_first_keeps_running(tmp_path: Any) -> None:
    first_finished = threading.Event()

    class FakeModels:
        def generate_content(self, *, model: str, contents: str) -> SimpleNamespace:
            if model == "gemini-first":
                time.sleep(0.25)
                first_finished.set()
                return make_response("from first", prompt_tokens=100, candidate_tokens=100)
            time.sleep(0.01)
            return make_response("from second", prompt_tokens=1_000_000, candidate_tokens=0)

    client = SimpleNamespace(models=FakeModels())
    cfg = make_config(tmp_path, hedge_delay_seconds=0.05)
    app = create_app(config=cfg, client=client)

    with TestClient(app) as tc:
        resp = tc.post("/ask", json={"question": "Slow first?"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "from second"}
        assert tc.get("/stats").json()["total_cost_usd"] == 10.0

    # Verify the first model was allowed to keep running to completion.
    assert first_finished.wait(timeout=1.0)


def test_hedged_first_still_wins_if_faster_than_second(tmp_path: Any) -> None:
    class FakeModels:
        def generate_content(self, *, model: str, contents: str) -> SimpleNamespace:
            if model == "gemini-first":
                time.sleep(0.08)
                return make_response("from first", prompt_tokens=1_000_000, candidate_tokens=0)
            time.sleep(0.25)
            return make_response("from second", prompt_tokens=1_000_000, candidate_tokens=0)

    client = SimpleNamespace(models=FakeModels())
    cfg = make_config(tmp_path, hedge_delay_seconds=0.04)
    app = create_app(config=cfg, client=client)

    with TestClient(app) as tc:
        resp = tc.post("/ask", json={"question": "First wins race?"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "from first"}
        assert tc.get("/stats").json()["total_cost_usd"] == 1.0


def test_streaming_hedged_when_first_stalls(tmp_path: Any) -> None:
    first_finished = threading.Event()

    class FakeModels:
        def generate_content_stream(self, *, model: str, contents: str):
            if model == "gemini-first":
                time.sleep(0.25)
                first_finished.set()
                yield SimpleNamespace(text="late", usage_metadata=make_usage(10, 10))
                return
            yield SimpleNamespace(text="fast ", usage_metadata=None)
            yield SimpleNamespace(text="second", usage_metadata=make_usage(1_000_000, 0))

    client = SimpleNamespace(models=FakeModels())
    cfg = make_config(tmp_path, hedge_delay_seconds=0.05)
    app = create_app(config=cfg, client=client)

    with TestClient(app) as tc:
        with tc.stream("POST", "/ask", json={"question": "Stream stall?", "stream": True}) as resp:
            assert resp.status_code == 200
            body = resp.read().decode("utf-8")

        events = parse_sse_events(body)
        assert events == [
            json.dumps({"text": "fast "}),
            json.dumps({"text": "second"}),
            "[DONE]",
        ]
        assert tc.get("/stats").json()["total_cost_usd"] == 10.0

    assert first_finished.wait(timeout=1.0)


def test_streaming_fallback_when_first_fails(tmp_path: Any) -> None:
    class FakeModels:
        def generate_content_stream(self, *, model: str, contents: str):
            if model == "gemini-first":
                raise RuntimeError("stream error")
            yield SimpleNamespace(text="backup", usage_metadata=make_usage(0, 1_000_000))

    client = SimpleNamespace(models=FakeModels())
    cfg = make_config(tmp_path)
    app = create_app(config=cfg, client=client)

    with TestClient(app) as tc:
        with tc.stream("POST", "/ask", json={"question": "Stream fail?", "stream": True}) as resp:
            assert resp.status_code == 200
            body = resp.read().decode("utf-8")

        events = parse_sse_events(body)
        assert events == [json.dumps({"text": "backup"}), "[DONE]"]
        assert tc.get("/stats").json()["total_cost_usd"] == 20.0


def test_caching_hits_and_expiration(tmp_path: Any) -> None:
    call_count = 0

    class FakeModels:
        def generate_content(self, *, model: str, contents: str) -> SimpleNamespace:
            nonlocal call_count
            call_count += 1
            return make_response(f"answer-{call_count}", prompt_tokens=1_000_000, candidate_tokens=0)

    client = SimpleNamespace(models=FakeModels())
    cfg = make_config(tmp_path, cache_seconds=0.15)
    app = create_app(config=cfg, client=client)

    with TestClient(app) as tc:
        r1 = tc.post("/ask", json={"question": "Q1"})
        assert r1.json() == {"answer": "answer-1"}

        # Cached non-streaming hit
        r2 = tc.post("/ask", json={"question": "Q1"})
        assert r2.json() == {"answer": "answer-1"}
        assert call_count == 1

        # Cached streaming hit
        with tc.stream("POST", "/ask", json={"question": "Q1", "stream": True}) as r3:
            body = r3.read().decode("utf-8")
        assert parse_sse_events(body) == [json.dumps({"text": "answer-1"}), "[DONE]"]
        assert call_count == 1

        # Wait for cache expiration
        time.sleep(0.2)
        r4 = tc.post("/ask", json={"question": "Q1"})
        assert r4.json() == {"answer": "answer-2"}
        assert call_count == 2

        # Total cost = 2 uncached calls * $1.0 = $2.0
        assert tc.get("/stats").json()["total_cost_usd"] == 2.0

    logs = read_log_lines(cfg.log_file)
    assert len(logs) == 4
    assert [entry["cost_usd"] for entry in logs] == [1.0, 0.0, 0.0, 1.0]
