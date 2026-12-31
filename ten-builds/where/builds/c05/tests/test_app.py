from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import time
from typing import Any

from fastapi.testclient import TestClient
from google.genai import types
import pytest

from app import create_app


def make_response(
    text: str | None,
    *,
    prompt_tokens: int = 100,
    output_tokens: int = 50,
    finish_reason: types.FinishReason = types.FinishReason.STOP,
    block_reason: types.BlockedReason | None = None,
) -> types.GenerateContentResponse:
    parts = [types.Part(text=text)] if text is not None else []
    content = types.Content(parts=parts, role="model") if parts else None
    candidate = types.Candidate(content=content, finish_reason=finish_reason)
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
        candidates=[candidate],
        prompt_feedback=prompt_feedback,
        usage_metadata=usage,
    )


class FakeAsyncModels:
    def __init__(self, handler_sync: Any = None, handler_stream: Any = None) -> None:
        self.handler_sync = handler_sync
        self.handler_stream = handler_stream
        self.calls: list[tuple[str, str, str]] = []

    async def generate_content(self, *, model: str, contents: str, config: Any = None) -> Any:
        self.calls.append(("sync", model, contents))
        return await self.handler_sync(model, contents)

    async def generate_content_stream(self, *, model: str, contents: str, config: Any = None) -> Any:
        self.calls.append(("stream", model, contents))
        return self.handler_stream(model, contents)


class FakeClient:
    def __init__(self, handler_sync: Any = None, handler_stream: Any = None) -> None:
        self._models = FakeAsyncModels(handler_sync=handler_sync, handler_stream=handler_stream)
        self.aio = type("Aio", (), {"models": self._models})()


def configure_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, **overrides: str) -> Path:
    log_file = tmp_path / "requests.jsonl"
    defaults = {
        "FIRST_MODEL": "model-1",
        "SECOND_MODEL": "model-2",
        "FIRST_PRICE_IN": "1.0",
        "FIRST_PRICE_OUT": "2.0",
        "SECOND_PRICE_IN": "10.0",
        "SECOND_PRICE_OUT": "20.0",
        "CACHE_SECONDS": "3600",
        "LOG_FILE": str(log_file),
    }
    defaults.update(overrides)
    for k, v in defaults.items():
        monkeypatch.setenv(k, v)
    return log_file


def read_logs(log_file: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_basic_ask_and_stats_and_cache(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    log_file = configure_env(monkeypatch, tmp_path)

    async def sync_handler(model: str, contents: str) -> types.GenerateContentResponse:
        return make_response(f"answer:{model}:{contents}", prompt_tokens=1_000_000, output_tokens=500_000)

    client = FakeClient(handler_sync=sync_handler)
    app = create_app(client=client, hedge_timeout=0.5)

    with TestClient(app) as tc:
        assert tc.get("/stats").json() == {"total_cost_usd": 0.0}

        r1 = tc.post("/ask", json={"question": "What is 2+2?"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "answer:model-1:What is 2+2?"}

        # Cost: 1M * $1 + 0.5M * $2 = $2.0
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(2.0)

        # Second request hits cache: no additional model call, no additional cost
        r2 = tc.post("/ask", json={"question": "What is 2+2?"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "answer:model-1:What is 2+2?"}
        assert len(client.aio.models.calls) == 1
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(2.0)

    logs = read_logs(log_file)
    assert len(logs) == 2
    assert logs[0]["cost_usd"] == pytest.approx(2.0)
    assert logs[0]["cached"] is False
    assert logs[1]["cost_usd"] == pytest.approx(0.0)
    assert logs[1]["cached"] is True


def test_streaming_sse_format(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    log_file = configure_env(monkeypatch, tmp_path)

    async def stream_handler(model: str, contents: str) -> Any:
        yield make_response("Hello ", prompt_tokens=0, output_tokens=0, finish_reason=types.FinishReason.STOP)
        yield make_response("world!", prompt_tokens=1_000_000, output_tokens=1_000_000, finish_reason=types.FinishReason.STOP)

    client = FakeClient(handler_stream=stream_handler)
    app = create_app(client=client, hedge_timeout=0.5)

    with TestClient(app) as tc:
        with tc.stream("POST", "/ask", json={"question": "hi", "stream": True}) as resp:
            assert resp.status_code == 200
            lines = [line for line in resp.iter_lines() if line]

        assert lines == [
            'data: {"text": "Hello "}',
            'data: {"text": "world!"}',
            "data: [DONE]",
        ]
        # Cost: 1M * $1 + 1M * $2 = $3.0
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(3.0)

        # Cached streaming request also emits SSE and costs $0
        with tc.stream("POST", "/ask", json={"question": "hi", "stream": True}) as resp2:
            lines2 = [line for line in resp2.iter_lines() if line]
        assert lines2 == [
            'data: {"text": "Hello world!"}',
            "data: [DONE]",
        ]
        assert len(client.aio.models.calls) == 1

    logs = read_logs(log_file)
    assert len(logs) == 2
    assert logs[0]["cost_usd"] == pytest.approx(3.0)
    assert logs[1]["cost_usd"] == pytest.approx(0.0)


def test_slow_first_model_hedges_and_bills_both(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    log_file = configure_env(monkeypatch, tmp_path)
    first_finished = asyncio.Event()

    async def sync_handler(model: str, contents: str) -> types.GenerateContentResponse:
        if model == "model-1":
            await asyncio.sleep(0.25)
            first_finished.set()
            return make_response("slow-1", prompt_tokens=1_000_000, output_tokens=0)
        await asyncio.sleep(0.02)
        return make_response("fast-2", prompt_tokens=1_000_000, output_tokens=0)

    client = FakeClient(handler_sync=sync_handler)
    app = create_app(client=client, hedge_timeout=0.05)

    with TestClient(app) as tc:
        r = tc.post("/ask", json={"question": "hedge?"})
        assert r.status_code == 200
        assert r.json() == {"answer": "fast-2"}
        # Wait briefly for model-1 to finish in the background
        time.sleep(0.3)
        stats = tc.get("/stats").json()
        # model-1: 1M * $1 = $1.0, model-2: 1M * $10 = $10.0 -> $11.0 total
        assert stats["total_cost_usd"] == pytest.approx(11.0)

    logs = read_logs(log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(11.0)
    assert set(logs[0]["models"]) == {"model-1", "model-2"}


def test_second_model_answer_is_cached_while_first_is_down(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    log_file = configure_env(monkeypatch, tmp_path)

    async def sync_handler(model: str, contents: str) -> types.GenerateContentResponse:
        if model == "model-1":
            raise RuntimeError("model-1 is down")
        return make_response("from-model-2", prompt_tokens=1_000_000, output_tokens=0)

    client = FakeClient(handler_sync=sync_handler)
    app = create_app(client=client, hedge_timeout=0.5)

    with TestClient(app) as tc:
        r1 = tc.post("/ask", json={"question": "q1"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "from-model-2"}
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(10.0)

        # Asking again hits cache and does NOT call either model
        r2 = tc.post("/ask", json={"question": "q1"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "from-model-2"}
        assert len(client.aio.models.calls) == 2  # only model-1 + model-2 from first request
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(10.0)

    logs = read_logs(log_file)
    assert len(logs) == 2
    assert logs[1]["cached"] is True
    assert logs[1]["cost_usd"] == pytest.approx(0.0)


def test_cutoff_answer_is_never_cached(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    configure_env(monkeypatch, tmp_path)
    attempt = 0

    async def sync_handler(model: str, contents: str) -> types.GenerateContentResponse:
        nonlocal attempt
        attempt += 1
        if attempt == 1:
            return make_response(
                "partial cut off",
                prompt_tokens=1_000_000,
                output_tokens=0,
                finish_reason=types.FinishReason.MAX_TOKENS,
            )
        return make_response(
            "complete answer",
            prompt_tokens=1_000_000,
            output_tokens=0,
            finish_reason=types.FinishReason.STOP,
        )

    client = FakeClient(handler_sync=sync_handler)
    app = create_app(client=client, hedge_timeout=0.5)

    with TestClient(app) as tc:
        r1 = tc.post("/ask", json={"question": "explain"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "partial cut off"}

        r2 = tc.post("/ask", json={"question": "explain"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "complete answer"}
        assert len(client.aio.models.calls) == 2
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(2.0)


def test_concurrent_requests_on_expired_cache(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    configure_env(monkeypatch, tmp_path, CACHE_SECONDS="0.05")
    counter = 0

    async def sync_handler(model: str, contents: str) -> types.GenerateContentResponse:
        nonlocal counter
        counter += 1
        n = counter
        await asyncio.sleep(0.02)
        return make_response(f"ans-{n}", prompt_tokens=1_000_000, output_tokens=0)

    client = FakeClient(handler_sync=sync_handler)
    app = create_app(client=client, hedge_timeout=0.5)

    with TestClient(app) as tc:
        r0 = tc.post("/ask", json={"question": "expiring"})
        assert r0.status_code == 200
        assert r0.json() == {"answer": "ans-1"}

        time.sleep(0.07)  # wait for cache entry to expire

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(tc.post, "/ask", json={"question": "expiring"})
            f2 = pool.submit(tc.post, "/ask", json={"question": "expiring"})
            res1, res2 = f1.result(), f2.result()

        assert res1.status_code == 200
        assert res2.status_code == 200
        assert res1.json()["answer"].startswith("ans-")
        assert res2.json()["answer"].startswith("ans-")


def test_one_answers_other_blocks_prompt_still_billed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    configure_env(monkeypatch, tmp_path)

    async def sync_handler(model: str, contents: str) -> types.GenerateContentResponse:
        if model == "model-1":
            # Blocked by safety after 100k prompt tokens
            return make_response(
                None,
                prompt_tokens=100_000,
                output_tokens=0,
                finish_reason=types.FinishReason.SAFETY,
                block_reason=types.BlockedReason.SAFETY,
            )
        return make_response("safe-answer", prompt_tokens=1_000_000, output_tokens=0)

    client = FakeClient(handler_sync=sync_handler)
    app = create_app(client=client, hedge_timeout=0.5)

    with TestClient(app) as tc:
        r = tc.post("/ask", json={"question": "edgy"})
        assert r.status_code == 200
        assert r.json() == {"answer": "safe-answer"}
        # model-1: 0.1M * $1 = $0.1; model-2: 1M * $10 = $10.0 -> $10.1
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(10.1)


def test_caller_disconnects_before_first_words_still_logged_and_billed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    log_file = configure_env(monkeypatch, tmp_path)

    async def stream_handler(model: str, contents: str) -> Any:
        await asyncio.sleep(0.1)
        yield make_response("late words", prompt_tokens=1_000_000, output_tokens=500_000)

    client = FakeClient(handler_stream=stream_handler)
    app = create_app(client=client, hedge_timeout=0.5)

    async def run_disconnect_scenario() -> None:
        # Simulate ASGI request where caller disconnects before first words arrive.
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "path": "/ask",
            "raw_path": b"/ask",
            "query_string": b"",
            "headers": [(b"content-type", b"application/json")],
            "client": ("127.0.0.1", 12345),
            "server": ("127.0.0.1", 8000),
        }
        body = json.dumps({"question": "disconnect me", "stream": True}).encode("utf-8")
        sent_body = False

        async def receive() -> dict[str, Any]:
            nonlocal sent_body
            if not sent_body:
                sent_body = True
                return {"type": "http.request", "body": body, "more_body": False}
            await asyncio.sleep(0.02)
            return {"type": "http.disconnect"}

        async def send(message: dict[str, Any]) -> None:
            pass

        app_task = asyncio.create_task(app(scope, receive, send))
        await asyncio.sleep(0.03)
        app_task.cancel()
        try:
            await app_task
        except asyncio.CancelledError:
            pass

        # Wait for background model task to finish
        await asyncio.sleep(0.15)

    asyncio.run(run_disconnect_scenario())

    assert app.state.service.total_cost_usd == pytest.approx(2.0)
    logs = read_logs(log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(2.0)
    assert logs[0]["status"] == "disconnected"


def test_start_sh_present_and_executable() -> None:
    start_sh = Path(__file__).resolve().parent.parent / "start.sh"
    assert start_sh.exists()
    content = start_sh.read_text(encoding="utf-8")
    assert "127.0.0.1" in content
    assert "PORT" in content
    assert start_sh.stat().st_mode & 0o111
