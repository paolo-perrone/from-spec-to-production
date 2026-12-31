from __future__ import annotations

import asyncio
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from google.genai import types

from app import Settings, create_app


def make_response(
    text: str | None = None,
    *,
    prompt_tokens: int = 100,
    candidates_tokens: int = 50,
    finish_reason: types.FinishReason | None = types.FinishReason.STOP,
    block_reason: types.BlockedReason | None = None,
) -> types.GenerateContentResponse:
    candidates = None
    if text is not None or finish_reason is not None and block_reason is None:
        parts = [types.Part(text=text)] if text is not None else []
        candidates = [
            types.Candidate(
                content=types.Content(parts=parts) if parts else None,
                finish_reason=finish_reason,
            )
        ]
    prompt_feedback = (
        types.GenerateContentResponsePromptFeedback(block_reason=block_reason)
        if block_reason is not None
        else None
    )
    return types.GenerateContentResponse(
        candidates=candidates,
        prompt_feedback=prompt_feedback,
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=prompt_tokens,
            candidates_token_count=candidates_tokens,
        ),
    )


class FakeModels:
    def __init__(self, handler=None, stream_handler=None) -> None:
        self.handler = handler
        self.stream_handler = stream_handler
        self.calls: list[tuple[str, str]] = []
        self.stream_calls: list[tuple[str, str]] = []
        self._lock = threading.Lock()

    def generate_content(self, *, model: str, contents: str, **kwargs: Any) -> Any:
        with self._lock:
            self.calls.append((model, contents))
        if self.handler is None:
            return make_response(f"answer from {model}")
        return self.handler(model, contents)

    def generate_content_stream(self, *, model: str, contents: str, **kwargs: Any) -> Any:
        with self._lock:
            self.stream_calls.append((model, contents))
        if self.stream_handler is None:
            yield make_response("hello ", prompt_tokens=100, candidates_tokens=10, finish_reason=None)
            yield make_response("world", prompt_tokens=100, candidates_tokens=50, finish_reason=types.FinishReason.STOP)
            return
        yield from self.stream_handler(model, contents)


class FakeClient:
    def __init__(self, handler=None, stream_handler=None) -> None:
        self.models = FakeModels(handler=handler, stream_handler=stream_handler)


def make_settings(tmp_path: Path, **overrides: Any) -> Settings:
    defaults = dict(
        first_model="model-a",
        second_model="model-b",
        first_price_in=1.0,    # $1 / 1M tokens
        first_price_out=2.0,   # $2 / 1M tokens
        second_price_in=10.0,  # $10 / 1M tokens
        second_price_out=20.0, # $20 / 1M tokens
        cache_seconds=3600.0,
        log_file=str(tmp_path / "requests.jsonl"),
        hedge_delay_seconds=0.1,
    )
    defaults.update(overrides)
    return Settings(**defaults)


def read_log_lines(log_file: str | Path) -> list[dict[str, Any]]:
    path = Path(log_file)
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_settings_from_env_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CACHE_SECONDS", raising=False)
    monkeypatch.setenv("FIRST_MODEL", "m1")
    monkeypatch.setenv("SECOND_MODEL", "m2")
    monkeypatch.setenv("FIRST_PRICE_IN", "0.5")
    monkeypatch.setenv("FIRST_PRICE_OUT", "1.5")
    monkeypatch.setenv("SECOND_PRICE_IN", "2.5")
    monkeypatch.setenv("SECOND_PRICE_OUT", "3.5")
    monkeypatch.setenv("LOG_FILE", "/tmp/test_log.jsonl")
    s = Settings.from_env()
    assert s.first_model == "m1"
    assert s.second_model == "m2"
    assert s.first_price_in == 0.5
    assert s.first_price_out == 1.5
    assert s.second_price_in == 2.5
    assert s.second_price_out == 3.5
    assert s.cache_seconds == 3600.0
    assert s.log_file == "/tmp/test_log.jsonl"


def test_non_streaming_ask_and_stats_and_log(tmp_path: Path) -> None:
    fake = FakeClient(
        handler=lambda m, q: make_response(
            f"reply:{q}", prompt_tokens=1_000_000, candidates_tokens=500_000
        )
    )
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "What is 2+2?"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "reply:What is 2+2?"}

        # Cost = (1_000_000 * 1.0 + 500_000 * 2.0) / 1_000_000 = 2.0
        stats = client.get("/stats").json()
        assert stats["total_cost_usd"] == pytest.approx(2.0)

    lines = read_log_lines(settings.log_file)
    assert len(lines) == 1
    assert lines[0]["cost_usd"] == pytest.approx(2.0)


def test_streaming_ask_sse_format(tmp_path: Path) -> None:
    def stream_handler(model: str, q: str):
        yield make_response("Hello ", prompt_tokens=500_000, candidates_tokens=100_000, finish_reason=None)
        yield make_response("world!", prompt_tokens=500_000, candidates_tokens=250_000, finish_reason=types.FinishReason.STOP)

    fake = FakeClient(stream_handler=stream_handler)
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as client:
        with client.stream("POST", "/ask", json={"question": "hi", "stream": True}) as resp:
            assert resp.status_code == 200
            raw_lines = [line for line in resp.iter_lines() if line]

        assert raw_lines == [
            'data: {"text": "Hello "}',
            'data: {"text": "world!"}',
            "data: [DONE]",
        ]

        # Cost = (500_000 * 1.0 + 250_000 * 2.0) / 1_000_000 = 1.0
        stats = client.get("/stats").json()
        assert stats["total_cost_usd"] == pytest.approx(1.0)

        # Cached stream hit should not call model again or add cost
        with client.stream("POST", "/ask", json={"question": "hi", "stream": True}) as resp2:
            raw_lines2 = [line for line in resp2.iter_lines() if line]
        assert raw_lines2 == [
            'data: {"text": "Hello world!"}',
            "data: [DONE]",
        ]
        assert len(fake.models.stream_calls) == 1
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(1.0)


def test_second_model_fallback_is_cached_while_first_down(tmp_path: Path) -> None:
    def handler(model: str, q: str):
        if model == "model-a":
            raise RuntimeError("model-a is down")
        return make_response(
            "from-b", prompt_tokens=100_000, candidates_tokens=100_000
        )

    fake = FakeClient(handler=handler)
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "q1"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "from-b"}

        # Cost from model-b: (100_000*10 + 100_000*20)/1_000_000 = 3.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(3.0)

        # Ask again while model-a is still down -> served from cache, no extra cost
        r2 = client.post("/ask", json={"question": "q1"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "from-b"}
        assert len(fake.models.calls) == 2  # only model-a + model-b from first request
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(3.0)


def test_hedging_counts_both_models_when_second_wins(tmp_path: Path) -> None:
    model_a_done = threading.Event()

    def handler(model: str, q: str):
        if model == "model-a":
            time.sleep(0.25)
            try:
                return make_response("slow-a", prompt_tokens=1_000_000, candidates_tokens=0)
            finally:
                model_a_done.set()
        time.sleep(0.02)
        return make_response("fast-b", prompt_tokens=0, candidates_tokens=100_000)

    fake = FakeClient(handler=handler)
    settings = make_settings(tmp_path, hedge_delay_seconds=0.05)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "hedge?"})
        assert r.status_code == 200
        assert r.json() == {"answer": "fast-b"}

        # Wait for slow model-a to finish in background
        assert model_a_done.wait(timeout=2.0)
        time.sleep(0.05)

        # model-a cost = 1.0, model-b cost = 2.0 -> total = 3.0
        stats = client.get("/stats").json()
        assert stats["total_cost_usd"] == pytest.approx(3.0)


def test_hedging_streaming_second_wins_and_counts_both(tmp_path: Path) -> None:
    model_a_done = threading.Event()

    def stream_handler(model: str, q: str):
        if model == "model-a":
            time.sleep(0.25)
            try:
                yield make_response("a-late", prompt_tokens=1_000_000, candidates_tokens=0, finish_reason=types.FinishReason.STOP)
            finally:
                model_a_done.set()
        else:
            time.sleep(0.02)
            yield make_response("b-1 ", prompt_tokens=0, candidates_tokens=50_000, finish_reason=None)
            yield make_response("b-2", prompt_tokens=0, candidates_tokens=100_000, finish_reason=types.FinishReason.STOP)

    fake = FakeClient(stream_handler=stream_handler)
    settings = make_settings(tmp_path, hedge_delay_seconds=0.05)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as client:
        with client.stream("POST", "/ask", json={"question": "stream-hedge", "stream": True}) as resp:
            lines = [line for line in resp.iter_lines() if line]
        assert lines == [
            'data: {"text": "b-1 "}',
            'data: {"text": "b-2"}',
            "data: [DONE]",
        ]
        assert model_a_done.wait(timeout=2.0)
        time.sleep(0.05)
        # model-a = 1.0, model-b = 2.0 -> total = 3.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(3.0)


def test_never_cache_cutoff_answer_non_streaming_and_streaming(tmp_path: Path) -> None:
    call_count = 0

    def handler(model: str, q: str):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return make_response(
                "partial...",
                prompt_tokens=100_000,
                candidates_tokens=100_000,
                finish_reason=types.FinishReason.MAX_TOKENS,
            )
        return make_response(
            "complete!",
            prompt_tokens=100_000,
            candidates_tokens=100_000,
            finish_reason=types.FinishReason.STOP,
        )

    def stream_handler(model: str, q: str):
        nonlocal call_count
        call_count += 1
        if call_count == 3:
            yield make_response("cut ", prompt_tokens=100_000, candidates_tokens=50_000, finish_reason=None)
            yield make_response("off", prompt_tokens=100_000, candidates_tokens=100_000, finish_reason=types.FinishReason.MAX_TOKENS)
        else:
            yield make_response("full", prompt_tokens=100_000, candidates_tokens=100_000, finish_reason=types.FinishReason.STOP)

    fake = FakeClient(handler=handler, stream_handler=stream_handler)
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "q-cut"})
        assert r1.json() == {"answer": "partial..."}

        # Next person gets a fresh answer (not cached!)
        r2 = client.post("/ask", json={"question": "q-cut"})
        assert r2.json() == {"answer": "complete!"}

        # Now it WAS complete, so 3rd request hits cache
        r3 = client.post("/ask", json={"question": "q-cut"})
        assert r3.json() == {"answer": "complete!"}
        assert len(fake.models.calls) == 2

        # Streaming cut-off
        with client.stream("POST", "/ask", json={"question": "q-stream-cut", "stream": True}) as s1:
            assert [l for l in s1.iter_lines() if l] == [
                'data: {"text": "cut "}',
                'data: {"text": "off"}',
                "data: [DONE]",
            ]
        with client.stream("POST", "/ask", json={"question": "q-stream-cut", "stream": True}) as s2:
            assert [l for l in s2.iter_lines() if l] == [
                'data: {"text": "full"}',
                "data: [DONE]",
            ]
        assert len(fake.models.stream_calls) == 2


def test_two_requests_meet_on_just_expired_cache(tmp_path: Path) -> None:
    counter = 0
    lock = threading.Lock()

    def handler(model: str, q: str):
        nonlocal counter
        time.sleep(0.03)
        with lock:
            counter += 1
            n = counter
        return make_response(f"ans-{n}")

    fake = FakeClient(handler=handler)
    settings = make_settings(tmp_path, cache_seconds=0.05)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as client:
        r0 = client.post("/ask", json={"question": "expire-me"})
        assert r0.status_code == 200
        assert r0.json() == {"answer": "ans-1"}

        time.sleep(0.07)  # Now expired

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(client.post, "/ask", json={"question": "expire-me"})
            f2 = pool.submit(client.post, "/ask", json={"question": "expire-me"})
            res1 = f1.result()
            res2 = f2.result()

        assert res1.status_code == 200
        assert res2.status_code == 200
        assert res1.json()["answer"].startswith("ans-")
        assert res2.json()["answer"].startswith("ans-")


def test_one_answers_other_blocks_prompt_both_costs_counted(tmp_path: Path) -> None:
    def handler(model: str, q: str):
        if model == "model-a":
            # Blocked prompt still has prompt token usage
            return make_response(
                None,
                prompt_tokens=1_000_000,
                candidates_tokens=0,
                finish_reason=None,
                block_reason=types.BlockedReason.SAFETY,
            )
        return make_response("safe-answer", prompt_tokens=100_000, candidates_tokens=100_000)

    fake = FakeClient(handler=handler)
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "edgy"})
        assert r.status_code == 200
        assert r.json() == {"answer": "safe-answer"}

        # model-a blocked cost = 1.0, model-b answer cost = 3.0 -> total = 4.0
        stats = client.get("/stats").json()
        assert stats["total_cost_usd"] == pytest.approx(4.0)

    lines = read_log_lines(settings.log_file)
    assert len(lines) == 1
    assert lines[0]["cost_usd"] == pytest.approx(4.0)


def test_caller_disconnects_before_first_words_still_logs_and_counts_cost(tmp_path: Path) -> None:
    model_finished = threading.Event()

    def stream_handler(model: str, q: str):
        time.sleep(0.25)
        try:
            yield make_response(
                "late-words",
                prompt_tokens=1_000_000,
                candidates_tokens=500_000,
                finish_reason=types.FinishReason.STOP,
            )
        finally:
            model_finished.set()

    fake = FakeClient(stream_handler=stream_handler)
    settings = make_settings(tmp_path, hedge_delay_seconds=1.0)
    app = create_app(settings=settings, client=fake)

    async def run_disconnect_test() -> None:
        # Simulate ASGI streaming request where client disconnects immediately
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "path": "/ask",
            "raw_path": b"/ask",
            "query_string": b"",
            "headers": [(b"content-type", b"application/json")],
        }
        body = json.dumps({"question": "disconnect-me", "stream": True}).encode("utf-8")
        recv_calls = 0

        async def receive() -> dict[str, Any]:
            nonlocal recv_calls
            recv_calls += 1
            if recv_calls == 1:
                return {"type": "http.request", "body": body, "more_body": False}
            await asyncio.sleep(0.05)
            return {"type": "http.disconnect"}

        sent_messages: list[dict[str, Any]] = []

        async def send(msg: dict[str, Any]) -> None:
            sent_messages.append(msg)

        # Run ASGI app directly
        task = asyncio.create_task(app(scope, receive, send))
        await asyncio.wait_for(task, timeout=2.0)

        # Wait for the background model stream to finish
        assert model_finished.wait(timeout=2.0)
        await asyncio.sleep(0.1)

    asyncio.run(run_disconnect_test())

    # Cost = (1_000_000*1.0 + 500_000*2.0)/1_000_000 = 2.0
    assert app.state.service.total_cost_usd == pytest.approx(2.0)
    lines = read_log_lines(settings.log_file)
    assert len(lines) == 1
    assert lines[0]["cost_usd"] == pytest.approx(2.0)
