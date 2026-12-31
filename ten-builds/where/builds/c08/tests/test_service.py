import asyncio
import json
from pathlib import Path
import threading
import time
from types import SimpleNamespace
from typing import Any

from fastapi.testclient import TestClient
from google.genai import types
import httpx
import pytest

from main import Settings, create_app


def make_usage(prompt_tokens: int, output_tokens: int) -> types.GenerateContentResponseUsageMetadata:
    return types.GenerateContentResponseUsageMetadata(
        prompt_token_count=prompt_tokens,
        candidates_token_count=output_tokens,
    )


def make_response(
    text: str | None,
    *,
    finish_reason: types.FinishReason = types.FinishReason.STOP,
    prompt_tokens: int = 100,
    output_tokens: int = 50,
) -> types.GenerateContentResponse:
    content = (
        types.Content(parts=[types.Part(text=text)])
        if text is not None
        else None
    )
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=content, finish_reason=finish_reason)],
        usage_metadata=make_usage(prompt_tokens, output_tokens),
    )


def read_log_lines(log_file: Path) -> list[dict[str, Any]]:
    if not log_file.exists():
        return []
    return [
        json.loads(line)
        for line in log_file.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def make_settings(tmp_path: Path, **overrides: Any) -> Settings:
    defaults = dict(
        first_model="model-a",
        second_model="model-b",
        first_price_in=1.0,
        first_price_out=2.0,
        second_price_in=3.0,
        second_price_out=4.0,
        cache_seconds=3600.0,
        log_file=str(tmp_path / "requests.jsonl"),
        hedge_timeout=1.0,
    )
    defaults.update(overrides)
    return Settings(**defaults)


class FakeModels:
    def __init__(self, generate_fn=None, stream_fn=None) -> None:
        self._generate_fn = generate_fn
        self._stream_fn = stream_fn
        self.calls: list[tuple[str, str, str]] = []

    def generate_content(self, *, model: str, contents: str, config: Any = None) -> Any:
        self.calls.append(("sync", model, contents))
        if self._generate_fn is None:
            raise RuntimeError("generate_content not configured")
        return self._generate_fn(model, contents)

    def generate_content_stream(self, *, model: str, contents: str, config: Any = None) -> Any:
        self.calls.append(("stream", model, contents))
        if self._stream_fn is None:
            raise RuntimeError("generate_content_stream not configured")
        return self._stream_fn(model, contents)


class FakeClient:
    def __init__(self, generate_fn=None, stream_fn=None) -> None:
        self.models = FakeModels(generate_fn=generate_fn, stream_fn=stream_fn)


def test_env_settings_defaults(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("CACHE_SECONDS", raising=False)
    monkeypatch.setenv("FIRST_MODEL", "m1")
    monkeypatch.setenv("SECOND_MODEL", "m2")
    monkeypatch.setenv("FIRST_PRICE_IN", "0.5")
    monkeypatch.setenv("FIRST_PRICE_OUT", "1.5")
    monkeypatch.setenv("SECOND_PRICE_IN", "2.5")
    monkeypatch.setenv("SECOND_PRICE_OUT", "3.5")
    log_path = tmp_path / "env.jsonl"
    monkeypatch.setenv("LOG_FILE", str(log_path))

    s = Settings.from_env()
    assert s.first_model == "m1"
    assert s.second_model == "m2"
    assert s.first_price_in == 0.5
    assert s.first_price_out == 1.5
    assert s.second_price_in == 2.5
    assert s.second_price_out == 3.5
    assert s.cache_seconds == 3600.0
    assert s.log_file == str(log_path)
    assert s.hedge_timeout == 2.0


def test_basic_ask_and_stats_and_cache(tmp_path: Path) -> None:
    client_mock = FakeClient(
        generate_fn=lambda m, q: make_response(f"ans:{m}:{q}", prompt_tokens=1000, output_tokens=500)
    )
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=client_mock)

    # Expected cost: (1000 * 1.0 + 500 * 2.0) / 1e6 = 0.002
    expected_cost = (1000 * 1.0 + 500 * 2.0) / 1_000_000.0

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "What is 2+2?"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "ans:model-a:What is 2+2?"}

        # Second call hits cache -> no new model call, cost 0.
        r2 = client.post("/ask", json={"question": "What is 2+2?"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "ans:model-a:What is 2+2?"}

        stats = client.get("/stats")
        assert stats.status_code == 200
        assert stats.json()["total_cost_usd"] == pytest.approx(expected_cost)

    assert len(client_mock.models.calls) == 1
    logs = read_log_lines(Path(settings.log_file))
    assert len(logs) == 2
    assert logs[0]["cost_usd"] == pytest.approx(expected_cost)
    assert logs[0]["cached"] is False
    assert logs[1]["cost_usd"] == 0.0
    assert logs[1]["cached"] is True


def test_streaming_sse_format_and_cache(tmp_path: Path) -> None:
    def stream_fn(model: str, q: str):
        yield make_response("Hello ", finish_reason=types.FinishReason.FINISH_REASON_UNSPECIFIED, prompt_tokens=0, output_tokens=0)
        yield make_response("world!", finish_reason=types.FinishReason.STOP, prompt_tokens=200, output_tokens=100)

    client_mock = FakeClient(stream_fn=stream_fn)
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=client_mock)
    expected_cost = (200 * 1.0 + 100 * 2.0) / 1_000_000.0

    with TestClient(app) as client:
        with client.stream("POST", "/ask", json={"question": "hi", "stream": True}) as resp:
            assert resp.status_code == 200
            lines = [line for line in resp.iter_lines() if line]

        assert lines == [
            'data: {"text": "Hello "}',
            'data: {"text": "world!"}',
            "data: [DONE]",
        ]

        # Cached streaming response
        with client.stream("POST", "/ask", json={"question": "hi", "stream": True}) as resp2:
            lines2 = [line for line in resp2.iter_lines() if line]
        assert lines2 == [
            'data: {"text": "Hello world!"}',
            "data: [DONE]",
        ]

        stats = client.get("/stats").json()
        assert stats["total_cost_usd"] == pytest.approx(expected_cost)

    assert len(client_mock.models.calls) == 1


def test_never_cache_cutoff_answer_sync_and_stream(tmp_path: Path) -> None:
    calls = {"sync": 0, "stream": 0}

    def gen_fn(model: str, q: str):
        calls["sync"] += 1
        if calls["sync"] == 1:
            return make_response("partial", finish_reason=types.FinishReason.MAX_TOKENS)
        return make_response("complete", finish_reason=types.FinishReason.STOP)

    def stream_fn(model: str, q: str):
        calls["stream"] += 1
        if calls["stream"] == 1:
            yield make_response("cut-", finish_reason=types.FinishReason.MAX_TOKENS)
        else:
            yield make_response("full", finish_reason=types.FinishReason.STOP)

    client_mock = FakeClient(generate_fn=gen_fn, stream_fn=stream_fn)
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=client_mock)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "q1"})
        assert r1.json() == {"answer": "partial"}
        r2 = client.post("/ask", json={"question": "q1"})
        assert r2.json() == {"answer": "complete"}
        r3 = client.post("/ask", json={"question": "q1"})
        assert r3.json() == {"answer": "complete"}
        assert calls["sync"] == 2

        with client.stream("POST", "/ask", json={"question": "q2", "stream": True}) as s1:
            lines1 = [l for l in s1.iter_lines() if l]
        assert lines1 == ['data: {"text": "cut-"}', "data: [DONE]"]

        with client.stream("POST", "/ask", json={"question": "q2", "stream": True}) as s2:
            lines2 = [l for l in s2.iter_lines() if l]
        assert lines2 == ['data: {"text": "full"}', "data: [DONE]"]
        assert calls["stream"] == 2


def test_second_model_answers_when_first_fails_and_is_cached(tmp_path: Path) -> None:
    def gen_fn(model: str, q: str):
        if model == "model-a":
            raise RuntimeError("model-a is down")
        return make_response("from-b", prompt_tokens=100, output_tokens=50)

    client_mock = FakeClient(generate_fn=gen_fn)
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=client_mock)
    expected_cost = (100 * 3.0 + 50 * 4.0) / 1_000_000.0

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "hello"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "from-b"}

        # Asking again must hit cache and NOT call model-a or model-b.
        r2 = client.post("/ask", json={"question": "hello"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "from-b"}

        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(expected_cost)

    assert len(client_mock.models.calls) == 2  # only from first request


def test_slow_first_model_hedges_to_second_and_both_costs_logged(tmp_path: Path) -> None:
    first_started = threading.Event()

    def gen_fn(model: str, q: str):
        if model == "model-a":
            first_started.set()
            time.sleep(0.35)
            return make_response("slow-a", prompt_tokens=1000, output_tokens=100)
        return make_response("fast-b", prompt_tokens=200, output_tokens=50)

    client_mock = FakeClient(generate_fn=gen_fn)
    settings = make_settings(tmp_path, hedge_timeout=0.1)
    app = create_app(settings=settings, client=client_mock)

    cost_a = (1000 * 1.0 + 100 * 2.0) / 1_000_000.0
    cost_b = (200 * 3.0 + 50 * 4.0) / 1_000_000.0

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "hedge-me"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "fast-b"}

    # After lifespan drain, both model-a and model-b finished.
    logs = read_log_lines(Path(settings.log_file))
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(cost_a + cost_b)
    assert set(logs[0]["models"]) == {"model-a", "model-b"}

    # Verify total_cost_usd includes both.
    assert app.state.service.total_cost_usd == pytest.approx(cost_a + cost_b)


def test_slow_first_model_streaming_hedges_to_second_and_both_costs_logged(tmp_path: Path) -> None:
    def stream_fn(model: str, q: str):
        if model == "model-a":
            time.sleep(0.3)
            yield make_response("slow-a", finish_reason=types.FinishReason.STOP, prompt_tokens=500, output_tokens=100)
        else:
            yield make_response("fast-", finish_reason=types.FinishReason.FINISH_REASON_UNSPECIFIED, prompt_tokens=0, output_tokens=0)
            yield make_response("b", finish_reason=types.FinishReason.STOP, prompt_tokens=100, output_tokens=50)

    client_mock = FakeClient(stream_fn=stream_fn)
    settings = make_settings(tmp_path, hedge_timeout=0.1)
    app = create_app(settings=settings, client=client_mock)

    cost_a = (500 * 1.0 + 100 * 2.0) / 1_000_000.0
    cost_b = (100 * 3.0 + 50 * 4.0) / 1_000_000.0

    with TestClient(app) as client:
        with client.stream("POST", "/ask", json={"question": "hedge-stream", "stream": True}) as resp:
            lines = [l for l in resp.iter_lines() if l]
        assert lines == [
            'data: {"text": "fast-"}',
            'data: {"text": "b"}',
            "data: [DONE]",
        ]

    logs = read_log_lines(Path(settings.log_file))
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(cost_a + cost_b)
    assert app.state.service.total_cost_usd == pytest.approx(cost_a + cost_b)


def test_blocked_first_model_and_second_answers_both_costs_in_total(tmp_path: Path) -> None:
    def gen_fn(model: str, q: str):
        if model == "model-a":
            return make_response(
                None,
                finish_reason=types.FinishReason.SAFETY,
                prompt_tokens=400,
                output_tokens=0,
            )
        return make_response("safe-b", prompt_tokens=400, output_tokens=100)

    client_mock = FakeClient(generate_fn=gen_fn)
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=client_mock)

    cost_a = (400 * 1.0 + 0 * 2.0) / 1_000_000.0
    cost_b = (400 * 3.0 + 100 * 4.0) / 1_000_000.0

    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "edgy"})
        assert r.status_code == 200
        assert r.json() == {"answer": "safe-b"}
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(cost_a + cost_b)

    logs = read_log_lines(Path(settings.log_file))
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(cost_a + cost_b)


@pytest.mark.anyio
async def test_two_requests_meet_on_just_expired_cache(tmp_path: Path) -> None:
    counter = {"n": 0}

    def gen_fn(model: str, q: str):
        counter["n"] += 1
        time.sleep(0.05)
        return make_response(f"fresh-{counter['n']}")

    client_mock = FakeClient(generate_fn=gen_fn)
    settings = make_settings(tmp_path, cache_seconds=0.1)
    app = create_app(settings=settings, client=client_mock)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
        r0 = await ac.post("/ask", json={"question": "expire-me"})
        assert r0.status_code == 200
        await asyncio.sleep(0.12)  # cache just expired

        r1, r2 = await asyncio.gather(
            ac.post("/ask", json={"question": "expire-me"}),
            ac.post("/ask", json={"question": "expire-me"}),
        )
        assert r1.status_code == 200
        assert r2.status_code == 200
        assert "fresh-" in r1.json()["answer"]
        assert "fresh-" in r2.json()["answer"]


@pytest.mark.anyio
async def test_caller_leaves_before_first_words_still_logs_and_counts_cost(tmp_path: Path) -> None:
    def stream_fn(model: str, q: str):
        time.sleep(0.15)
        yield make_response("late words", finish_reason=types.FinishReason.STOP, prompt_tokens=300, output_tokens=150)

    client_mock = FakeClient(stream_fn=stream_fn)
    settings = make_settings(tmp_path, hedge_timeout=1.0)
    app = create_app(settings=settings, client=client_mock)
    expected_cost = (300 * 1.0 + 150 * 2.0) / 1_000_000.0

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
        req_task = asyncio.create_task(
            ac.post("/ask", json={"question": "disconnect", "stream": True})
        )
        await asyncio.sleep(0.03)
        req_task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await req_task

        # Wait for the background model stream & log finalizer to finish.
        await app.state.service.drain()
        stats = await ac.get("/stats")
        assert stats.json()["total_cost_usd"] == pytest.approx(expected_cost)

    logs = read_log_lines(Path(settings.log_file))
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(expected_cost)
