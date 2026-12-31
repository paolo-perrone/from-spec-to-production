from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import threading
import time
from typing import Any, Callable

from fastapi.testclient import TestClient
from google.genai import types
import pytest

from app import Settings, create_app


def make_response(
    text: str | None,
    finish_reason: types.FinishReason | None = types.FinishReason.STOP,
    prompt_tokens: int = 0,
    output_tokens: int = 0,
    block_reason: types.BlockedReason | None = None,
) -> types.GenerateContentResponse:
    candidates = None
    if text is not None or finish_reason is not None:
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
    usage = types.GenerateContentResponseUsageMetadata(
        prompt_token_count=prompt_tokens,
        candidates_token_count=output_tokens,
    )
    return types.GenerateContentResponse(
        candidates=candidates,
        prompt_feedback=prompt_feedback,
        usage_metadata=usage,
    )


class FakeModels:
    def __init__(
        self,
        non_stream_fn: Callable[[str, str], Any] | None = None,
        stream_fn: Callable[[str, str], Any] | None = None,
    ) -> None:
        self._non_stream_fn = non_stream_fn
        self._stream_fn = stream_fn
        self.calls: list[tuple[str, str, str]] = []
        self._lock = threading.Lock()

    def generate_content(self, *, model: str, contents: str) -> Any:
        with self._lock:
            self.calls.append(("non_stream", model, contents))
        assert self._non_stream_fn is not None
        return self._non_stream_fn(model, contents)

    def generate_content_stream(self, *, model: str, contents: str) -> Any:
        with self._lock:
            self.calls.append(("stream", model, contents))
        assert self._stream_fn is not None
        return self._stream_fn(model, contents)


class FakeClient:
    def __init__(self, models: FakeModels) -> None:
        self.models = models


def make_settings(tmp_path: Path, **overrides: Any) -> Settings:
    defaults = dict(
        first_model="model-1",
        second_model="model-2",
        first_price_in=1.0,
        first_price_out=2.0,
        second_price_in=10.0,
        second_price_out=20.0,
        cache_seconds=3600.0,
        log_file=str(tmp_path / "requests.jsonl"),
        hedge_delay=0.05,
    )
    defaults.update(overrides)
    return Settings(**defaults)


def read_logs(log_file: str) -> list[dict[str, Any]]:
    p = Path(log_file)
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_non_stream_basic_and_cost_logging(tmp_path: Path) -> None:
    def handler(model: str, question: str) -> Any:
        return make_response(f"answer from {model}", prompt_tokens=1000, output_tokens=500)

    models = FakeModels(non_stream_fn=handler)
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=FakeClient(models))

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "What is 2+2?"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "answer from model-1"}

        stats = client.get("/stats").json()
        expected_cost = (1000 * 1.0 + 500 * 2.0) / 1_000_000.0
        assert stats["total_cost_usd"] == pytest.approx(expected_cost)

    logs = read_logs(settings.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(expected_cost)
    assert logs[0]["model"] == "model-1"


def test_stream_basic_sse_format(tmp_path: Path) -> None:
    def stream_handler(model: str, question: str) -> Any:
        yield make_response("Hello ", finish_reason=None, prompt_tokens=100, output_tokens=10)
        yield make_response("world!", finish_reason=types.FinishReason.STOP, prompt_tokens=100, output_tokens=20)

    models = FakeModels(stream_fn=stream_handler)
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=FakeClient(models))

    with TestClient(app) as client:
        with client.stream("POST", "/ask", json={"question": "hi", "stream": True}) as resp:
            assert resp.status_code == 200
            lines = [line for line in resp.iter_lines() if line]

        assert lines == [
            'data: {"text": "Hello "}',
            'data: {"text": "world!"}',
            "data: [DONE]",
        ]
        expected_cost = (100 * 1.0 + 20 * 2.0) / 1_000_000.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(expected_cost)

    logs = read_logs(settings.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(expected_cost)


def test_slow_first_model_hedges_both_costs_recorded(tmp_path: Path) -> None:
    first_finished = threading.Event()

    def handler(model: str, question: str) -> Any:
        if model == "model-1":
            time.sleep(0.18)
            first_finished.set()
            return make_response("from-1", prompt_tokens=1000, output_tokens=500)
        return make_response("from-2", prompt_tokens=1000, output_tokens=500)

    models = FakeModels(non_stream_fn=handler)
    settings = make_settings(tmp_path, hedge_delay=0.04)
    app = create_app(settings=settings, client=FakeClient(models))

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "slow test"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "from-2"}
        assert first_finished.wait(timeout=1.0)

    # After context exit (drain), both calls are in total_cost_usd and in the log line.
    cost1 = (1000 * 1.0 + 500 * 2.0) / 1_000_000.0
    cost2 = (1000 * 10.0 + 500 * 20.0) / 1_000_000.0
    total_expected = cost1 + cost2

    with TestClient(app) as client:
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(total_expected)

    logs = read_logs(settings.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(total_expected)
    assert set(logs[0]["models_called"]) == {"model-1", "model-2"}


def test_second_model_answer_is_cached_while_first_is_down(tmp_path: Path) -> None:
    def handler(model: str, question: str) -> Any:
        if model == "model-1":
            raise RuntimeError("model-1 is down")
        return make_response("from-2", prompt_tokens=500, output_tokens=200)

    models = FakeModels(non_stream_fn=handler)
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=FakeClient(models))

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "q1"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "from-2"}
        cost_after_first = client.get("/stats").json()["total_cost_usd"]
        assert cost_after_first > 0
        calls_after_first = len(models.calls)

        # Asking again hits the cache: no new model calls, no additional cost.
        r2 = client.post("/ask", json={"question": "q1"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "from-2"}
        assert len(models.calls) == calls_after_first
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(cost_after_first)

    logs = read_logs(settings.log_file)
    assert len(logs) == 2
    assert logs[1]["cost_usd"] == 0.0
    assert logs[1]["cached"] is True


def test_never_cache_cutoff_answer_non_stream_and_stream(tmp_path: Path) -> None:
    counter = {"n": 0}

    def non_stream_handler(model: str, question: str) -> Any:
        counter["n"] += 1
        if counter["n"] == 1:
            return make_response(
                "cut off",
                finish_reason=types.FinishReason.MAX_TOKENS,
                prompt_tokens=100,
                output_tokens=100,
            )
        return make_response(
            "complete",
            finish_reason=types.FinishReason.STOP,
            prompt_tokens=100,
            output_tokens=100,
        )

    stream_counter = {"n": 0}

    def stream_handler(model: str, question: str) -> Any:
        stream_counter["n"] += 1
        if stream_counter["n"] == 1:
            yield make_response("partial ", finish_reason=None, prompt_tokens=100, output_tokens=50)
            yield make_response("cut", finish_reason=types.FinishReason.MAX_TOKENS, prompt_tokens=100, output_tokens=100)
        else:
            yield make_response("full stream", finish_reason=types.FinishReason.STOP, prompt_tokens=100, output_tokens=50)

    models = FakeModels(non_stream_fn=non_stream_handler, stream_fn=stream_handler)
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=FakeClient(models))

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "q-cutoff"})
        assert r1.json() == {"answer": "cut off"}

        # Second caller gets a fresh answer because MAX_TOKENS was not cached.
        r2 = client.post("/ask", json={"question": "q-cutoff"})
        assert r2.json() == {"answer": "complete"}

        # Third caller gets the cached complete answer.
        r3 = client.post("/ask", json={"question": "q-cutoff"})
        assert r3.json() == {"answer": "complete"}
        assert counter["n"] == 2

        # Streaming cutoff is also never cached.
        with client.stream("POST", "/ask", json={"question": "q-stream-cutoff", "stream": True}) as s1:
            lines1 = [l for l in s1.iter_lines() if l]
        assert 'data: {"text": "partial "}' in lines1

        with client.stream("POST", "/ask", json={"question": "q-stream-cutoff", "stream": True}) as s2:
            lines2 = [l for l in s2.iter_lines() if l]
        assert lines2 == ['data: {"text": "full stream"}', "data: [DONE]"]
        assert stream_counter["n"] == 2


def test_two_requests_meet_on_expired_cache_entry(tmp_path: Path) -> None:
    barrier = threading.Barrier(2)
    call_count = {"n": 0}
    lock = threading.Lock()

    def handler(model: str, question: str) -> Any:
        with lock:
            call_count["n"] += 1
            n = call_count["n"]
        if n >= 2:
            # Synchronize the two concurrent post-expiry requests.
            try:
                barrier.wait(timeout=1.0)
            except threading.BrokenBarrierError:
                pass
        return make_response(f"ans-{n}", prompt_tokens=100, output_tokens=50)

    models = FakeModels(non_stream_fn=handler)
    settings = make_settings(tmp_path, cache_seconds=0.05)
    app = create_app(settings=settings, client=FakeClient(models))

    with TestClient(app) as client:
        r0 = client.post("/ask", json={"question": "expiring"})
        assert r0.status_code == 200
        assert r0.json() == {"answer": "ans-1"}

        time.sleep(0.08)

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(client.post, "/ask", json={"question": "expiring"})
            f2 = pool.submit(client.post, "/ask", json={"question": "expiring"})
            res1 = f1.result()
            res2 = f2.result()

        assert res1.status_code == 200
        assert res2.status_code == 200
        assert "answer" in res1.json()
        assert "answer" in res2.json()


def test_caller_disconnects_before_first_words_still_logs_and_costs(tmp_path: Path) -> None:
    def stream_handler(model: str, question: str) -> Any:
        time.sleep(0.15)
        yield make_response("late words", finish_reason=types.FinishReason.STOP, prompt_tokens=1000, output_tokens=500)

    models = FakeModels(stream_fn=stream_handler)
    settings = make_settings(tmp_path, hedge_delay=1.0)
    app = create_app(settings=settings, client=FakeClient(models))

    with TestClient(app) as client:
        with client.stream("POST", "/ask", json={"question": "disconnect", "stream": True}):
            # Leave immediately before any words arrive.
            pass

    expected_cost = (1000 * 1.0 + 500 * 2.0) / 1_000_000.0
    with TestClient(app) as client:
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(expected_cost)

    logs = read_logs(settings.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(expected_cost)


def test_one_answers_other_blocks_prompt_both_paid_in_total(tmp_path: Path) -> None:
    def handler(model: str, question: str) -> Any:
        if model == "model-1":
            # Blocked prompt still reports prompt_token_count in usage_metadata.
            return make_response(
                None,
                finish_reason=None,
                prompt_tokens=1000,
                output_tokens=0,
                block_reason=types.BlockedReason.SAFETY,
            )
        return make_response("allowed by model-2", prompt_tokens=1000, output_tokens=500)

    models = FakeModels(non_stream_fn=handler)
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=FakeClient(models))

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "edge prompt"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "allowed by model-2"}

        cost1 = (1000 * 1.0) / 1_000_000.0
        cost2 = (1000 * 10.0 + 500 * 20.0) / 1_000_000.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(cost1 + cost2)

    logs = read_logs(settings.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(cost1 + cost2)


def test_env_defaults(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("CACHE_SECONDS", raising=False)
    monkeypatch.setenv("FIRST_MODEL", "m1")
    monkeypatch.setenv("SECOND_MODEL", "m2")
    monkeypatch.setenv("FIRST_PRICE_IN", "0.5")
    monkeypatch.setenv("FIRST_PRICE_OUT", "1.5")
    monkeypatch.setenv("SECOND_PRICE_IN", "2.5")
    monkeypatch.setenv("SECOND_PRICE_OUT", "3.5")
    monkeypatch.setenv("LOG_FILE", str(tmp_path / "env.jsonl"))

    s = Settings.from_env()
    assert s.cache_seconds == 3600.0
    assert s.first_model == "m1"
    assert s.second_model == "m2"
    assert s.first_price_in == 0.5
    assert s.first_price_out == 1.5
    assert s.second_price_in == 2.5
    assert s.second_price_out == 3.5
