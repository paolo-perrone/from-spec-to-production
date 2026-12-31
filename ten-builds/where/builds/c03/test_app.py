from __future__ import annotations

import asyncio
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from google.genai import types

from app import ModelConfig, create_app


def make_usage(prompt_tokens: int, candidates_tokens: int) -> Any:
    return SimpleNamespace(
        prompt_token_count=prompt_tokens,
        candidates_token_count=candidates_tokens,
        thoughts_token_count=None,
    )


def make_response(
    text: str | None,
    *,
    finish_reason: Any = types.FinishReason.STOP,
    block_reason: Any = None,
    prompt_tokens: int = 100,
    candidates_tokens: int = 50,
) -> Any:
    candidates = []
    if text is not None or finish_reason is not None:
        candidates = [SimpleNamespace(finish_reason=finish_reason)]
    prompt_feedback = (
        SimpleNamespace(block_reason=block_reason) if block_reason is not None else None
    )
    return SimpleNamespace(
        text=text,
        candidates=candidates,
        prompt_feedback=prompt_feedback,
        usage_metadata=make_usage(prompt_tokens, candidates_tokens),
    )


def make_chunk(
    text: str | None,
    *,
    finish_reason: Any = None,
    block_reason: Any = None,
    prompt_tokens: int | None = None,
    candidates_tokens: int | None = None,
) -> Any:
    candidates = [SimpleNamespace(finish_reason=finish_reason)] if finish_reason is not None else []
    prompt_feedback = (
        SimpleNamespace(block_reason=block_reason) if block_reason is not None else None
    )
    usage = (
        make_usage(prompt_tokens or 0, candidates_tokens or 0)
        if (prompt_tokens is not None or candidates_tokens is not None)
        else None
    )
    return SimpleNamespace(
        text=text,
        candidates=candidates,
        prompt_feedback=prompt_feedback,
        usage_metadata=usage,
    )


class FakeModels:
    def __init__(self, gen_fn=None, stream_fn=None):
        self._gen_fn = gen_fn
        self._stream_fn = stream_fn
        self.calls: list[tuple[str, str, str]] = []
        self._lock = threading.Lock()

    def generate_content(self, *, model: str, contents: str) -> Any:
        with self._lock:
            self.calls.append(("generate_content", model, contents))
        return self._gen_fn(model, contents)

    def generate_content_stream(self, *, model: str, contents: str) -> Any:
        with self._lock:
            self.calls.append(("generate_content_stream", model, contents))
        return self._stream_fn(model, contents)


class FakeClient:
    def __init__(self, gen_fn=None, stream_fn=None):
        self.models = FakeModels(gen_fn=gen_fn, stream_fn=stream_fn)


def read_logs(log_path: Path) -> list[dict[str, Any]]:
    if not log_path.exists():
        return []
    return [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines() if line]


def test_basic_ask_and_stats_and_log(tmp_path: Path) -> None:
    log_path = tmp_path / "log.jsonl"
    client = FakeClient(
        gen_fn=lambda m, q: make_response(f"ans:{m}:{q}", prompt_tokens=1_000_000, candidates_tokens=500_000)
    )
    app = create_app(
        first_model=ModelConfig("m1", 2.0, 4.0),
        second_model=ModelConfig("m2", 10.0, 20.0),
        cache_seconds=3600,
        log_file=str(log_path),
        hedge_delay=0.2,
        client=client,
    )

    with TestClient(app) as tc:
        r = tc.post("/ask", json={"question": "hello"})
        assert r.status_code == 200
        assert r.json() == {"answer": "ans:m1:hello"}

        stats = tc.get("/stats").json()
        # 1M * $2 + 0.5M * $4 = $4.0
        assert stats["total_cost_usd"] == pytest.approx(4.0)

    logs = read_logs(log_path)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(4.0)
    assert logs[0]["model"] == "m1"
    assert len(client.models.calls) == 1


def test_streaming_sse_and_cache(tmp_path: Path) -> None:
    log_path = tmp_path / "log.jsonl"

    def stream_fn(model: str, q: str):
        yield make_chunk("Hello ")
        yield make_chunk(
            "world!",
            finish_reason=types.FinishReason.STOP,
            prompt_tokens=1000,
            candidates_tokens=2000,
        )

    client = FakeClient(stream_fn=stream_fn)
    app = create_app(
        first_model=ModelConfig("m1", 1.0, 2.0),
        second_model=ModelConfig("m2", 5.0, 10.0),
        cache_seconds=3600,
        log_file=str(log_path),
        hedge_delay=0.2,
        client=client,
    )

    with TestClient(app) as tc:
        with tc.stream("POST", "/ask", json={"question": "hi", "stream": True}) as resp:
            assert resp.status_code == 200
            lines = [line for line in resp.iter_lines() if line]
        assert lines == [
            'data: {"text": "Hello "}',
            'data: {"text": "world!"}',
            "data: [DONE]",
        ]

        # Second time should hit cache
        with tc.stream("POST", "/ask", json={"question": "hi", "stream": True}) as resp2:
            lines2 = [line for line in resp2.iter_lines() if line]
        assert lines2 == [
            'data: {"text": "Hello world!"}',
            "data: [DONE]",
        ]

        stats = tc.get("/stats").json()
        expected_cost = (1000 * 1.0 + 2000 * 2.0) / 1_000_000.0
        assert stats["total_cost_usd"] == pytest.approx(expected_cost)

    assert len(client.models.calls) == 1
    logs = read_logs(log_path)
    assert len(logs) == 2
    assert logs[0]["cost_usd"] == pytest.approx(expected_cost)
    assert logs[1]["cost_usd"] == pytest.approx(0.0)


def test_never_cache_cut_off_answer(tmp_path: Path) -> None:
    log_path = tmp_path / "log.jsonl"
    attempt = {"n": 0}

    def gen_fn(model: str, q: str):
        attempt["n"] += 1
        if attempt["n"] == 1:
            return make_response(
                "partial...",
                finish_reason=types.FinishReason.MAX_TOKENS,
                prompt_tokens=100,
                candidates_tokens=100,
            )
        return make_response(
            "complete answer",
            finish_reason=types.FinishReason.STOP,
            prompt_tokens=100,
            candidates_tokens=200,
        )

    client = FakeClient(gen_fn=gen_fn)
    app = create_app(
        first_model=ModelConfig("m1", 1.0, 2.0),
        second_model=ModelConfig("m2", 5.0, 10.0),
        cache_seconds=3600,
        log_file=str(log_path),
        hedge_delay=0.2,
        client=client,
    )

    with TestClient(app) as tc:
        r1 = tc.post("/ask", json={"question": "q1"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "partial..."}

        # Must NOT be cached, so next caller gets a fresh call
        r2 = tc.post("/ask", json={"question": "q1"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "complete answer"}

        # Third caller gets cached complete answer
        r3 = tc.post("/ask", json={"question": "q1"})
        assert r3.json() == {"answer": "complete answer"}

    assert len(client.models.calls) == 2


def test_never_cache_cut_off_stream(tmp_path: Path) -> None:
    log_path = tmp_path / "log.jsonl"
    attempt = {"n": 0}

    def stream_fn(model: str, q: str):
        attempt["n"] += 1
        if attempt["n"] == 1:
            yield make_chunk("half ")
            yield make_chunk(
                "cut",
                finish_reason=types.FinishReason.MAX_TOKENS,
                prompt_tokens=10,
                candidates_tokens=10,
            )
        else:
            yield make_chunk(
                "full",
                finish_reason=types.FinishReason.STOP,
                prompt_tokens=10,
                candidates_tokens=10,
            )

    client = FakeClient(stream_fn=stream_fn)
    app = create_app(
        first_model=ModelConfig("m1", 1.0, 2.0),
        second_model=ModelConfig("m2", 5.0, 10.0),
        cache_seconds=3600,
        log_file=str(log_path),
        hedge_delay=0.2,
        client=client,
    )

    with TestClient(app) as tc:
        with tc.stream("POST", "/ask", json={"question": "q", "stream": True}) as r1:
            lines1 = [l for l in r1.iter_lines() if l]
        assert lines1 == ['data: {"text": "half "}', 'data: {"text": "cut"}', "data: [DONE]"]

        with tc.stream("POST", "/ask", json={"question": "q", "stream": True}) as r2:
            lines2 = [l for l in r2.iter_lines() if l]
        assert lines2 == ['data: {"text": "full"}', "data: [DONE]"]

    assert len(client.models.calls) == 2


def test_streaming_hedged_slow_first_model(tmp_path: Path) -> None:
    log_path = tmp_path / "log.jsonl"

    def stream_fn(model: str, q: str):
        if model == "m1":
            time.sleep(0.25)
            yield make_chunk(
                "slow",
                finish_reason=types.FinishReason.STOP,
                prompt_tokens=1_000_000,
                candidates_tokens=0,
            )
        else:
            yield make_chunk("fast ", prompt_tokens=1_000_000, candidates_tokens=0)
            yield make_chunk(
                "win",
                finish_reason=types.FinishReason.STOP,
                prompt_tokens=1_000_000,
                candidates_tokens=0,
            )

    client = FakeClient(stream_fn=stream_fn)
    app = create_app(
        first_model=ModelConfig("m1", 2.0, 0.0),
        second_model=ModelConfig("m2", 5.0, 0.0),
        cache_seconds=3600,
        log_file=str(log_path),
        hedge_delay=0.05,
        client=client,
    )

    with TestClient(app) as tc:
        with tc.stream("POST", "/ask", json={"question": "q", "stream": True}) as resp:
            lines = [l for l in resp.iter_lines() if l]
        assert lines == [
            'data: {"text": "fast "}',
            'data: {"text": "win"}',
            "data: [DONE]",
        ]
        time.sleep(0.3)
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(7.0)

    logs = read_logs(log_path)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(7.0)


def test_second_model_caches_when_first_is_down(tmp_path: Path) -> None:
    log_path = tmp_path / "log.jsonl"

    def gen_fn(model: str, q: str):
        if model == "m1":
            raise RuntimeError("m1 is down")
        return make_response("from m2", prompt_tokens=1000, candidates_tokens=1000)

    client = FakeClient(gen_fn=gen_fn)
    app = create_app(
        first_model=ModelConfig("m1", 1.0, 2.0),
        second_model=ModelConfig("m2", 10.0, 20.0),
        cache_seconds=3600,
        log_file=str(log_path),
        hedge_delay=0.2,
        client=client,
    )

    with TestClient(app) as tc:
        r1 = tc.post("/ask", json={"question": "q"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "from m2"}

        # Asking again hits cache and pays nothing even while m1 is still down
        r2 = tc.post("/ask", json={"question": "q"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "from m2"}

        stats = tc.get("/stats").json()
        expected = (1000 * 10.0 + 1000 * 20.0) / 1_000_000.0
        assert stats["total_cost_usd"] == pytest.approx(expected)

    assert len(client.models.calls) == 2  # m1 + m2 once, second request cached


def test_concurrent_requests_on_just_expired_cache(tmp_path: Path) -> None:
    log_path = tmp_path / "log.jsonl"
    counter = {"n": 0}
    lock = threading.Lock()

    def gen_fn(model: str, q: str):
        time.sleep(0.02)
        with lock:
            counter["n"] += 1
            n = counter["n"]
        return make_response(f"ans-{n}", prompt_tokens=10, candidates_tokens=10)

    client = FakeClient(gen_fn=gen_fn)
    app = create_app(
        first_model=ModelConfig("m1", 1.0, 2.0),
        second_model=ModelConfig("m2", 5.0, 10.0),
        cache_seconds=0.05,
        log_file=str(log_path),
        hedge_delay=0.5,
        client=client,
    )

    with TestClient(app) as tc:
        r0 = tc.post("/ask", json={"question": "q"})
        assert r0.status_code == 200

        # Wait for cache to expire
        time.sleep(0.07)

        # Two concurrent requests meet on the just-expired entry
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(tc.post, "/ask", json={"question": "q"})
            f2 = pool.submit(tc.post, "/ask", json={"question": "q"})
            res1 = f1.result()
            res2 = f2.result()

        assert res1.status_code == 200
        assert res2.status_code == 200
        assert "answer" in res1.json()
        assert "answer" in res2.json()


def test_slow_first_model_hedged_both_costs_logged_and_totaled(tmp_path: Path) -> None:
    log_path = tmp_path / "log.jsonl"

    def gen_fn(model: str, q: str):
        if model == "m1":
            time.sleep(0.25)
            return make_response("from m1", prompt_tokens=1_000_000, candidates_tokens=0)
        time.sleep(0.02)
        return make_response("from m2", prompt_tokens=1_000_000, candidates_tokens=0)

    client = FakeClient(gen_fn=gen_fn)
    app = create_app(
        first_model=ModelConfig("m1", 2.0, 0.0),
        second_model=ModelConfig("m2", 5.0, 0.0),
        cache_seconds=3600,
        log_file=str(log_path),
        hedge_delay=0.05,
        client=client,
    )

    with TestClient(app) as tc:
        r = tc.post("/ask", json={"question": "slow"})
        assert r.status_code == 200
        assert r.json() == {"answer": "from m2"}
        # Wait for m1 to finish in the background
        time.sleep(0.35)
        stats = tc.get("/stats").json()
        # Both m1 ($2) and m2 ($5) must be in total
        assert stats["total_cost_usd"] == pytest.approx(7.0)

    logs = read_logs(log_path)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(7.0)


def test_one_answers_other_blocks_prompt_paid_answer_in_total(tmp_path: Path) -> None:
    log_path = tmp_path / "log.jsonl"

    def gen_fn(model: str, q: str):
        if model == "m1":
            return make_response(
                None,
                finish_reason=None,
                block_reason=types.BlockedReason.SAFETY,
                prompt_tokens=1_000_000,
                candidates_tokens=0,
            )
        return make_response("safe answer", prompt_tokens=1_000_000, candidates_tokens=1_000_000)

    client = FakeClient(gen_fn=gen_fn)
    app = create_app(
        first_model=ModelConfig("m1", 1.0, 2.0),
        second_model=ModelConfig("m2", 3.0, 4.0),
        cache_seconds=3600,
        log_file=str(log_path),
        hedge_delay=0.2,
        client=client,
    )

    with TestClient(app) as tc:
        r = tc.post("/ask", json={"question": "edge"})
        assert r.status_code == 200
        assert r.json() == {"answer": "safe answer"}
        stats = tc.get("/stats").json()
        # m1 ($1) + m2 ($3 + $4 = $7) = $8
        assert stats["total_cost_usd"] == pytest.approx(8.0)

    logs = read_logs(log_path)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(8.0)


def test_caller_leaves_before_first_words_still_logs_and_counts_cost(tmp_path: Path) -> None:
    log_path = tmp_path / "log.jsonl"

    def gen_fn(model: str, q: str):
        time.sleep(0.15)
        return make_response("late answer", prompt_tokens=1_000_000, candidates_tokens=500_000)

    client = FakeClient(gen_fn=gen_fn)
    app = create_app(
        first_model=ModelConfig("m1", 2.0, 4.0),
        second_model=ModelConfig("m2", 10.0, 20.0),
        cache_seconds=3600,
        log_file=str(log_path),
        hedge_delay=1.0,
        client=client,
    )

    async def run_and_cancel() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            task = asyncio.create_task(ac.post("/ask", json={"question": "disconnect"}))
            await asyncio.sleep(0.03)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            # Allow background model call + finalize to complete
            await asyncio.sleep(0.25)
            stats = (await ac.get("/stats")).json()
            assert stats["total_cost_usd"] == pytest.approx(4.0)

    asyncio.run(run_and_cancel())
    logs = read_logs(log_path)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(4.0)


def test_streaming_caller_leaves_before_first_words_still_logs_and_counts_cost(
    tmp_path: Path,
) -> None:
    log_path = tmp_path / "log.jsonl"

    def stream_fn(model: str, q: str):
        time.sleep(0.15)
        yield make_chunk(
            "late",
            finish_reason=types.FinishReason.STOP,
            prompt_tokens=1_000_000,
            candidates_tokens=500_000,
        )

    client = FakeClient(stream_fn=stream_fn)
    app = create_app(
        first_model=ModelConfig("m1", 2.0, 4.0),
        second_model=ModelConfig("m2", 10.0, 20.0),
        cache_seconds=3600,
        log_file=str(log_path),
        hedge_delay=1.0,
        client=client,
    )

    async def run_and_cancel() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            async with ac.stream("POST", "/ask", json={"question": "dc-stream", "stream": True}) as resp:
                assert resp.status_code == 200
                # Leave before reading first words
            await asyncio.sleep(0.25)
            stats = (await ac.get("/stats")).json()
            assert stats["total_cost_usd"] == pytest.approx(4.0)

    asyncio.run(run_and_cancel())
    logs = read_logs(log_path)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(4.0)


def test_env_configuration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    log_path = tmp_path / "env_log.jsonl"
    monkeypatch.setenv("FIRST_MODEL", "env-m1")
    monkeypatch.setenv("SECOND_MODEL", "env-m2")
    monkeypatch.setenv("FIRST_PRICE_IN", "3.0")
    monkeypatch.setenv("FIRST_PRICE_OUT", "6.0")
    monkeypatch.setenv("SECOND_PRICE_IN", "10.0")
    monkeypatch.setenv("SECOND_PRICE_OUT", "20.0")
    monkeypatch.setenv("LOG_FILE", str(log_path))
    monkeypatch.delenv("CACHE_SECONDS", raising=False)

    app = create_app(
        client=FakeClient(
            gen_fn=lambda m, q: make_response(m, prompt_tokens=1_000_000, candidates_tokens=1_000_000)
        )
    )
    assert app.state.service.cache_seconds == 3600.0
    with TestClient(app) as tc:
        r = tc.post("/ask", json={"question": "env"})
        assert r.json() == {"answer": "env-m1"}
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(9.0)
    assert len(read_logs(log_path)) == 1
