from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from google.genai import types

from app import Settings, create_app


def make_response(
    text: str | None,
    *,
    finish_reason: types.FinishReason = types.FinishReason.STOP,
    in_tokens: int = 100,
    out_tokens: int = 50,
    block_reason: types.BlockedReason | None = None,
) -> types.GenerateContentResponse:
    candidates = []
    if text is not None:
        candidates.append(
            types.Candidate(
                content=types.Content(parts=[types.Part(text=text)]),
                finish_reason=finish_reason,
            )
        )
    elif block_reason is None:
        candidates.append(
            types.Candidate(
                content=types.Content(parts=[]),
                finish_reason=finish_reason,
            )
        )

    prompt_feedback = None
    if block_reason is not None:
        prompt_feedback = types.GenerateContentResponsePromptFeedback(block_reason=block_reason)

    return types.GenerateContentResponse(
        candidates=candidates,
        prompt_feedback=prompt_feedback,
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=in_tokens,
            candidates_token_count=out_tokens,
        ),
    )


class FakeAsyncModels:
    def __init__(self, handler_non_stream=None, handler_stream=None) -> None:
        self.handler_non_stream = handler_non_stream
        self.handler_stream = handler_stream
        self.calls: list[tuple[str, str, str]] = []

    async def generate_content(self, *, model: str, contents: str, config: Any = None) -> Any:
        self.calls.append(("non_stream", model, contents))
        return await self.handler_non_stream(model, contents)

    async def generate_content_stream(self, *, model: str, contents: str, config: Any = None) -> Any:
        self.calls.append(("stream", model, contents))
        return self.handler_stream(model, contents)


class FakeAio:
    def __init__(self, models: FakeAsyncModels) -> None:
        self.models = models


class FakeClient:
    def __init__(self, handler_non_stream=None, handler_stream=None) -> None:
        self.models_impl = FakeAsyncModels(handler_non_stream, handler_stream)
        self.aio = FakeAio(self.models_impl)


def make_settings(tmp_path: Path, **overrides: Any) -> Settings:
    log_file = tmp_path / "requests.jsonl"
    defaults = dict(
        first_model="model-a",
        second_model="model-b",
        first_pricing=Settings.from_env().first_pricing.__class__(price_in=1.0, price_out=2.0),
        second_pricing=Settings.from_env().second_pricing.__class__(price_in=10.0, price_out=20.0),
        cache_seconds=3600.0,
        log_file=log_file,
        hedge_delay_seconds=0.05,
    )
    defaults.update(overrides)
    return Settings(**defaults)


def read_logs(log_file: Path) -> list[dict[str, Any]]:
    if not log_file.exists():
        return []
    return [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines() if line.strip()]


def parse_sse(body: str) -> list[str]:
    events = []
    for block in body.strip().split("\n\n"):
        if block.startswith("data: "):
            events.append(block[len("data: "):])
    return events


def test_settings_from_env_defaults(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("CACHE_SECONDS", raising=False)
    monkeypatch.delenv("HEDGE_DELAY_SECONDS", raising=False)
    monkeypatch.setenv("FIRST_MODEL", "gemini-2.5-flash")
    monkeypatch.setenv("SECOND_MODEL", "gemini-2.5-pro")
    monkeypatch.setenv("FIRST_PRICE_IN", "0.5")
    monkeypatch.setenv("FIRST_PRICE_OUT", "1.5")
    monkeypatch.setenv("SECOND_PRICE_IN", "2.5")
    monkeypatch.setenv("SECOND_PRICE_OUT", "5.0")
    monkeypatch.setenv("LOG_FILE", str(tmp_path / "app.jsonl"))

    s = Settings.from_env()
    assert s.cache_seconds == 3600.0
    assert s.hedge_delay_seconds == 2.0
    assert s.first_model == "gemini-2.5-flash"
    assert s.second_model == "gemini-2.5-pro"
    assert s.first_pricing.price_in == 0.5
    assert s.first_pricing.price_out == 1.5
    assert s.second_pricing.price_in == 2.5
    assert s.second_pricing.price_out == 5.0
    assert s.log_file == tmp_path / "app.jsonl"


def test_non_stream_basic_and_cache(tmp_path: Path) -> None:
    async def handler(model: str, contents: str) -> Any:
        return make_response("Paris", in_tokens=1000, out_tokens=500)

    client = FakeClient(handler_non_stream=handler)
    settings = make_settings(tmp_path)
    app = create_app(client=client, settings=settings)

    with TestClient(app) as tc:
        r1 = tc.post("/ask", json={"question": "Capital of France?"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "Paris"}

        # Second call hits cache: no model call, 0 cost
        r2 = tc.post("/ask", json={"question": "Capital of France?"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "Paris"}

        stats = tc.get("/stats")
        assert stats.status_code == 200
        expected_cost = (1000 * 1.0 + 500 * 2.0) / 1_000_000.0
        assert stats.json()["total_cost_usd"] == pytest.approx(expected_cost)

    assert len(client.models_impl.calls) == 1
    logs = read_logs(settings.log_file)
    assert len(logs) == 2
    assert logs[0]["cost_usd"] == pytest.approx(expected_cost)
    assert logs[1]["cost_usd"] == 0.0
    assert logs[1]["cached"] is True


def test_stream_basic_sse_format(tmp_path: Path) -> None:
    async def stream_handler(model: str, contents: str):
        yield make_response("Hello ", finish_reason=types.FinishReason.FINISH_REASON_UNSPECIFIED, in_tokens=100, out_tokens=10)
        yield make_response("world!", finish_reason=types.FinishReason.STOP, in_tokens=100, out_tokens=20)

    client = FakeClient(handler_stream=stream_handler)
    settings = make_settings(tmp_path)
    app = create_app(client=client, settings=settings)

    with TestClient(app) as tc:
        r = tc.post("/ask", json={"question": "Say hi", "stream": True})
        assert r.status_code == 200
        assert "text/event-stream" in r.headers["content-type"]
        events = parse_sse(r.text)
        assert events == ['{"text": "Hello "}', '{"text": "world!"}', "[DONE]"]

        # Cached stream on repeat
        r2 = tc.post("/ask", json={"question": "Say hi", "stream": True})
        assert r2.status_code == 200
        assert parse_sse(r2.text) == ['{"text": "Hello world!"}', "[DONE]"]

        expected_cost = (100 * 1.0 + 20 * 2.0) / 1_000_000.0
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(expected_cost)

    logs = read_logs(settings.log_file)
    assert len(logs) == 2
    assert logs[0]["cost_usd"] == pytest.approx(expected_cost)
    assert logs[1]["cost_usd"] == 0.0


def test_never_cache_cutoff_answer(tmp_path: Path) -> None:
    counter = 0

    async def handler(model: str, contents: str) -> Any:
        nonlocal counter
        counter += 1
        if counter == 1:
            return make_response("Partial...", finish_reason=types.FinishReason.MAX_TOKENS, in_tokens=50, out_tokens=50)
        return make_response("Complete answer.", finish_reason=types.FinishReason.STOP, in_tokens=50, out_tokens=100)

    client = FakeClient(handler_non_stream=handler)
    settings = make_settings(tmp_path)
    app = create_app(client=client, settings=settings)

    with TestClient(app) as tc:
        r1 = tc.post("/ask", json={"question": "Explain everything"})
        assert r1.json() == {"answer": "Partial..."}

        r2 = tc.post("/ask", json={"question": "Explain everything"})
        assert r2.json() == {"answer": "Complete answer."}

    assert counter == 2


def test_second_model_fallback_is_cached_while_first_down(tmp_path: Path) -> None:
    async def handler(model: str, contents: str) -> Any:
        if model == "model-a":
            raise RuntimeError("model-a is down")
        return make_response("Backup answer", in_tokens=200, out_tokens=100)

    client = FakeClient(handler_non_stream=handler)
    settings = make_settings(tmp_path)
    app = create_app(client=client, settings=settings)

    with TestClient(app) as tc:
        r1 = tc.post("/ask", json={"question": "Who won?"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "Backup answer"}

        # First is still down, second should NOT be called again because answer is cached
        calls_before = len(client.models_impl.calls)
        r2 = tc.post("/ask", json={"question": "Who won?"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "Backup answer"}
        assert len(client.models_impl.calls) == calls_before

        expected_cost = (200 * 10.0 + 100 * 20.0) / 1_000_000.0
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(expected_cost)


def test_slow_first_model_hedges_and_logs_both_costs(tmp_path: Path) -> None:
    async def handler(model: str, contents: str) -> Any:
        if model == "model-a":
            await asyncio.sleep(0.18)
            return make_response("Slow A", in_tokens=1000, out_tokens=500)
        await asyncio.sleep(0.01)
        return make_response("Fast B", in_tokens=400, out_tokens=200)

    client = FakeClient(handler_non_stream=handler)
    settings = make_settings(tmp_path, hedge_delay_seconds=0.04)
    app = create_app(client=client, settings=settings)

    with TestClient(app) as tc:
        r = tc.post("/ask", json={"question": "Hedge test"})
        assert r.status_code == 200
        assert r.json() == {"answer": "Fast B"}

        cost_a = (1000 * 1.0 + 500 * 2.0) / 1_000_000.0
        cost_b = (400 * 10.0 + 200 * 20.0) / 1_000_000.0
        expected_total = cost_a + cost_b

        stats = tc.get("/stats").json()
        assert stats["total_cost_usd"] == pytest.approx(expected_total)

    logs = read_logs(settings.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(expected_total)


def test_slow_first_model_stream_hedges_and_logs_both_costs(tmp_path: Path) -> None:
    async def stream_handler(model: str, contents: str):
        if model == "model-a":
            await asyncio.sleep(0.18)
            yield make_response("Slow A", finish_reason=types.FinishReason.STOP, in_tokens=1000, out_tokens=500)
        else:
            await asyncio.sleep(0.01)
            yield make_response("Fast ", finish_reason=types.FinishReason.FINISH_REASON_UNSPECIFIED, in_tokens=400, out_tokens=100)
            yield make_response("B", finish_reason=types.FinishReason.STOP, in_tokens=400, out_tokens=200)

    client = FakeClient(handler_stream=stream_handler)
    settings = make_settings(tmp_path, hedge_delay_seconds=0.04)
    app = create_app(client=client, settings=settings)

    with TestClient(app) as tc:
        r = tc.post("/ask", json={"question": "Stream hedge", "stream": True})
        assert r.status_code == 200
        assert parse_sse(r.text) == ['{"text": "Fast "}', '{"text": "B"}', "[DONE]"]

        cost_a = (1000 * 1.0 + 500 * 2.0) / 1_000_000.0
        cost_b = (400 * 10.0 + 200 * 20.0) / 1_000_000.0
        expected_total = cost_a + cost_b
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(expected_total)

    logs = read_logs(settings.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(expected_total)


def test_concurrent_requests_on_expired_cache_both_get_answer(tmp_path: Path) -> None:
    calls = 0

    async def handler(model: str, contents: str) -> Any:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.02)
        return make_response(f"Answer {calls}", in_tokens=10, out_tokens=10)

    client = FakeClient(handler_non_stream=handler)
    settings = make_settings(tmp_path, cache_seconds=0.05)
    app = create_app(client=client, settings=settings)

    async def run() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            r0 = await ac.post("/ask", json={"question": "Expiring"})
            assert r0.status_code == 200
            await asyncio.sleep(0.07)  # expire cache

            r1, r2 = await asyncio.gather(
                ac.post("/ask", json={"question": "Expiring"}),
                ac.post("/ask", json={"question": "Expiring"}),
            )
            assert r1.status_code == 200
            assert r2.status_code == 200
            assert r1.json()["answer"].startswith("Answer ")
            assert r2.json()["answer"].startswith("Answer ")

    asyncio.run(run())


def test_one_model_answers_other_blocks_prompt_still_counts_paid_answer(tmp_path: Path) -> None:
    async def handler(model: str, contents: str) -> Any:
        if model == "model-a":
            # Blocked prompt (e.g. safety), billed only prompt tokens
            return make_response(
                None,
                in_tokens=100,
                out_tokens=0,
                block_reason=types.BlockedReason.SAFETY,
            )
        return make_response("Allowed by B", in_tokens=100, out_tokens=50)

    client = FakeClient(handler_non_stream=handler)
    settings = make_settings(tmp_path)
    app = create_app(client=client, settings=settings)

    with TestClient(app) as tc:
        r = tc.post("/ask", json={"question": "Sensitive question"})
        assert r.status_code == 200
        assert r.json() == {"answer": "Allowed by B"}

        cost_a = (100 * 1.0) / 1_000_000.0
        cost_b = (100 * 10.0 + 50 * 20.0) / 1_000_000.0
        expected_total = cost_a + cost_b
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(expected_total)

    logs = read_logs(settings.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(expected_total)


def test_caller_disconnects_before_first_words_still_logs_and_counts_cost(tmp_path: Path) -> None:
    started = asyncio.Event()

    async def stream_handler(model: str, contents: str):
        started.set()
        await asyncio.sleep(0.08)
        yield make_response("Late words", finish_reason=types.FinishReason.STOP, in_tokens=500, out_tokens=100)

    client = FakeClient(handler_stream=stream_handler)
    settings = make_settings(tmp_path, hedge_delay_seconds=5.0)
    app = create_app(client=client, settings=settings)

    async def run() -> None:
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
                task = asyncio.create_task(
                    ac.post("/ask", json={"question": "Disconnect me", "stream": True})
                )
                await started.wait()
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task

                # Wait for background model call & finalizer to settle
                await asyncio.sleep(0.15)
                stats_resp = await ac.get("/stats")
                assert stats_resp.status_code == 200
                expected_cost = (500 * 1.0 + 100 * 2.0) / 1_000_000.0
                assert stats_resp.json()["total_cost_usd"] == pytest.approx(expected_cost)

        logs = read_logs(settings.log_file)
        assert len(logs) == 1
        assert logs[0]["cost_usd"] == pytest.approx(expected_cost)

    asyncio.run(run())


def test_slow_first_model_still_wins_if_second_blocks_prompt(tmp_path: Path) -> None:
    async def handler(model: str, contents: str) -> Any:
        if model == "model-a":
            await asyncio.sleep(0.12)
            return make_response("First eventually answered", in_tokens=100, out_tokens=50)
        return make_response(
            None,
            in_tokens=80,
            out_tokens=0,
            block_reason=types.BlockedReason.SAFETY,
        )

    client = FakeClient(handler_non_stream=handler)
    settings = make_settings(tmp_path, hedge_delay_seconds=0.04)
    app = create_app(client=client, settings=settings)

    with TestClient(app) as tc:
        r = tc.post("/ask", json={"question": "Edge case"})
        assert r.status_code == 200
        assert r.json() == {"answer": "First eventually answered"}

        cost_a = (100 * 1.0 + 50 * 2.0) / 1_000_000.0
        cost_b = (80 * 10.0) / 1_000_000.0
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(cost_a + cost_b)
