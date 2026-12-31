from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from google.genai import types

from app import Settings, create_app


def make_response(
    text: str | None = "ok",
    prompt_tokens: int = 100,
    output_tokens: int = 50,
    finish_reason: types.FinishReason | None = types.FinishReason.STOP,
    block_reason: types.BlockedReason | None = None,
) -> types.GenerateContentResponse:
    candidates = []
    if block_reason is None:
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
            candidates_token_count=output_tokens,
        ),
    )


class FakeAsyncModels:
    def __init__(self, handler_non_stream=None, handler_stream=None) -> None:
        self._non_stream = handler_non_stream
        self._stream = handler_stream
        self.calls: list[tuple[str, str, str]] = []

    async def generate_content(self, *, model: str, contents: str, config: Any = None):
        self.calls.append(("non_stream", model, contents))
        if self._non_stream is None:
            return make_response(f"{model}:{contents}")
        res = self._non_stream(model, contents)
        if asyncio.iscoroutine(res):
            return await res
        return res

    async def generate_content_stream(self, *, model: str, contents: str, config: Any = None):
        self.calls.append(("stream", model, contents))
        if self._stream is None:
            async def default_gen():
                yield make_response("hello ", prompt_tokens=0, output_tokens=0, finish_reason=None)
                yield make_response("world", prompt_tokens=100, output_tokens=50, finish_reason=types.FinishReason.STOP)
            return default_gen()
        res = self._stream(model, contents)
        if asyncio.iscoroutine(res):
            return await res
        return res


class FakeClient:
    def __init__(self, handler_non_stream=None, handler_stream=None) -> None:
        self.aio = type("Aio", (), {"models": FakeAsyncModels(handler_non_stream, handler_stream)})()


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
        hedge_seconds=0.05,
    )
    defaults.update(overrides)
    return Settings(**defaults)


def read_logs(log_file: str) -> list[dict[str, Any]]:
    lines = Path(log_file).read_text(encoding="utf-8").strip().splitlines()
    return [json.loads(line) for line in lines]


def parse_sse_lines(body: str) -> list[str]:
    events = []
    for line in body.splitlines():
        if line.startswith("data: "):
            events.append(line[len("data: "):])
    return events


def test_basic_ask_and_stats_and_logging(tmp_path: Path):
    client = FakeClient(
        handler_non_stream=lambda model, q: make_response(
            f"ans:{q}", prompt_tokens=1_000_000, output_tokens=500_000
        )
    )
    settings = make_settings(tmp_path)
    app = create_app(client=client, settings=settings)

    with TestClient(app) as tc:
        resp = tc.post("/ask", json={"question": "What is 2+2?"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "ans:What is 2+2?"}

        stats = tc.get("/stats").json()
        # 1M * $1/1M + 0.5M * $2/1M = $1 + $1 = $2.0
        assert stats["total_cost_usd"] == pytest.approx(2.0)

    logs = read_logs(settings.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(2.0)
    assert logs[0]["winner"] == "model-a"


def test_streaming_sse_format_and_cost(tmp_path: Path):
    def stream_handler(model: str, q: str):
        async def gen():
            yield make_response("Part 1 ", prompt_tokens=0, output_tokens=0, finish_reason=None)
            yield make_response("Part 2", prompt_tokens=500_000, output_tokens=500_000, finish_reason=types.FinishReason.STOP)
        return gen()

    client = FakeClient(handler_stream=stream_handler)
    settings = make_settings(tmp_path)
    app = create_app(client=client, settings=settings)

    with TestClient(app) as tc:
        resp = tc.post("/ask", json={"question": "hi", "stream": True})
        assert resp.status_code == 200
        events = parse_sse_lines(resp.text)
        assert events == ['{"text": "Part 1 "}', '{"text": "Part 2"}', "[DONE]"]

        stats = tc.get("/stats").json()
        # 0.5M * $1 + 0.5M * $2 = $1.5
        assert stats["total_cost_usd"] == pytest.approx(1.5)


def test_never_cache_cutoff_answer_non_stream_and_stream(tmp_path: Path):
    call_count = 0

    def non_stream(model: str, q: str):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return make_response("partial", finish_reason=types.FinishReason.MAX_TOKENS)
        return make_response("complete", finish_reason=types.FinishReason.STOP)

    client = FakeClient(handler_non_stream=non_stream)
    settings = make_settings(tmp_path)
    app = create_app(client=client, settings=settings)

    with TestClient(app) as tc:
        r1 = tc.post("/ask", json={"question": "q1"})
        assert r1.json() == {"answer": "partial"}
        r2 = tc.post("/ask", json={"question": "q1"})
        assert r2.json() == {"answer": "complete"}
        r3 = tc.post("/ask", json={"question": "q1"})
        assert r3.json() == {"answer": "complete"}
    assert call_count == 2

    # Streaming cut-off should also not be cached
    stream_calls = 0

    def stream_handler(model: str, q: str):
        nonlocal stream_calls
        stream_calls += 1
        async def gen():
            if stream_calls == 1:
                yield make_response("cut", finish_reason=types.FinishReason.MAX_TOKENS)
            else:
                yield make_response("full", finish_reason=types.FinishReason.STOP)
        return gen()

    client2 = FakeClient(handler_stream=stream_handler)
    app2 = create_app(client=client2, settings=make_settings(tmp_path, log_file=str(tmp_path / "s.jsonl")))
    with TestClient(app2) as tc:
        s1 = tc.post("/ask", json={"question": "q2", "stream": True})
        assert parse_sse_lines(s1.text) == ['{"text": "cut"}', "[DONE]"]
        s2 = tc.post("/ask", json={"question": "q2", "stream": True})
        assert parse_sse_lines(s2.text) == ['{"text": "full"}', "[DONE]"]
        s3 = tc.post("/ask", json={"question": "q2", "stream": True})
        assert parse_sse_lines(s3.text) == ['{"text": "full"}', "[DONE]"]
    assert stream_calls == 2


def test_second_model_answer_is_cached_while_first_is_down(tmp_path: Path):
    def non_stream(model: str, q: str):
        if model == "model-a":
            raise RuntimeError("model-a is down")
        return make_response("from-b", prompt_tokens=1_000_000, output_tokens=0)

    client = FakeClient(handler_non_stream=non_stream)
    settings = make_settings(tmp_path)
    app = create_app(client=client, settings=settings)

    with TestClient(app) as tc:
        r1 = tc.post("/ask", json={"question": "same"})
        assert r1.json() == {"answer": "from-b"}
        cost_after_first = tc.get("/stats").json()["total_cost_usd"]
        assert cost_after_first == pytest.approx(3.0)

        # Second request should hit cache even though model-a is still down
        r2 = tc.post("/ask", json={"question": "same"})
        assert r2.json() == {"answer": "from-b"}
        cost_after_second = tc.get("/stats").json()["total_cost_usd"]
        assert cost_after_second == pytest.approx(3.0)

    assert len(client.aio.models.calls) == 2  # model-a once, model-b once; not called on r2


def test_two_requests_meet_on_expired_cache(tmp_path: Path):
    calls = 0

    async def non_stream(model: str, q: str):
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.02)
        return make_response(f"fresh-{calls}")

    client = FakeClient(handler_non_stream=non_stream)
    settings = make_settings(tmp_path, cache_seconds=0.05)
    app = create_app(client=client, settings=settings)

    async def run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            r0 = await ac.post("/ask", json={"question": "exp"})
            assert r0.status_code == 200
            await asyncio.sleep(0.06)  # expire cache
            r1, r2 = await asyncio.gather(
                ac.post("/ask", json={"question": "exp"}),
                ac.post("/ask", json={"question": "exp"}),
            )
            assert r1.status_code == 200
            assert r2.status_code == 200
            assert r1.json()["answer"].startswith("fresh-")
            assert r2.json()["answer"].startswith("fresh-")

    asyncio.run(run())


def test_slow_first_model_hedged_both_costs_logged_and_in_total(tmp_path: Path):
    async def non_stream(model: str, q: str):
        if model == "model-a":
            await asyncio.sleep(0.15)
            return make_response("slow-a", prompt_tokens=1_000_000, output_tokens=0)  # $1.0
        await asyncio.sleep(0.01)
        return make_response("fast-b", prompt_tokens=1_000_000, output_tokens=0)  # $3.0

    client = FakeClient(handler_non_stream=non_stream)
    settings = make_settings(tmp_path, hedge_seconds=0.05)
    app = create_app(client=client, settings=settings)

    with TestClient(app) as tc:
        t0 = time.monotonic()
        resp = tc.post("/ask", json={"question": "hedge"})
        elapsed = time.monotonic() - t0
        assert resp.json() == {"answer": "fast-b"}
        assert elapsed < 0.14  # returned fast-b before slow-a finished

    # After TestClient exits (lifespan awaits pending_tasks), both costs are recorded
    with TestClient(app) as tc:
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(4.0)

    logs = read_logs(settings.log_file)
    assert len(logs) == 1
    assert logs[0]["winner"] == "model-b"
    assert logs[0]["cost_usd"] == pytest.approx(4.0)
    assert len(logs[0]["calls"]) == 2


def test_slow_first_model_hedged_streaming_both_costs(tmp_path: Path):
    def stream_handler(model: str, q: str):
        async def gen():
            if model == "model-a":
                await asyncio.sleep(0.15)
                yield make_response("from-a", prompt_tokens=1_000_000, output_tokens=0)
            else:
                await asyncio.sleep(0.01)
                yield make_response("from-b", prompt_tokens=1_000_000, output_tokens=0)
        return gen()

    client = FakeClient(handler_stream=stream_handler)
    settings = make_settings(tmp_path, hedge_seconds=0.05)
    app = create_app(client=client, settings=settings)

    with TestClient(app) as tc:
        resp = tc.post("/ask", json={"question": "hedge-stream", "stream": True})
        assert parse_sse_lines(resp.text) == ['{"text": "from-b"}', "[DONE]"]

    with TestClient(app) as tc:
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(4.0)

    logs = read_logs(settings.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(4.0)


def test_caller_disconnects_before_first_words_still_logs_and_counts_cost(tmp_path: Path):
    def stream_handler(model: str, q: str):
        async def gen():
            await asyncio.sleep(0.08)
            yield make_response("late", prompt_tokens=1_000_000, output_tokens=0)
        return gen()

    client = FakeClient(handler_stream=stream_handler)
    settings = make_settings(tmp_path, hedge_seconds=5.0)
    app = create_app(client=client, settings=settings)

    async def run():
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
                async def consume():
                    async with ac.stream("POST", "/ask", json={"question": "bye", "stream": True}) as r:
                        async for _ in r.aiter_lines():
                            pass

                with pytest.raises(asyncio.TimeoutError):
                    await asyncio.wait_for(consume(), timeout=0.02)
            # Wait for background task to finish
            await asyncio.sleep(0.12)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac2:
                stats_resp = await ac2.get("/stats")
                assert stats_resp.json()["total_cost_usd"] == pytest.approx(1.0)

    asyncio.run(run())
    logs = read_logs(settings.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(1.0)


def test_one_model_answers_and_other_blocks_prompt(tmp_path: Path):
    def non_stream(model: str, q: str):
        if model == "model-a":
            return make_response(
                None,
                prompt_tokens=0,
                output_tokens=0,
                block_reason=types.BlockedReason.SAFETY,
            )
        return make_response("safe-answer", prompt_tokens=1_000_000, output_tokens=0)

    client = FakeClient(handler_non_stream=non_stream)
    settings = make_settings(tmp_path)
    app = create_app(client=client, settings=settings)

    with TestClient(app) as tc:
        resp = tc.post("/ask", json={"question": "edgy"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "safe-answer"}
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(3.0)

    logs = read_logs(settings.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(3.0)


def test_settings_from_env_defaults(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("FIRST_MODEL", "m1")
    monkeypatch.setenv("SECOND_MODEL", "m2")
    monkeypatch.setenv("FIRST_PRICE_IN", "0.5")
    monkeypatch.setenv("FIRST_PRICE_OUT", "1.5")
    monkeypatch.setenv("SECOND_PRICE_IN", "2.5")
    monkeypatch.setenv("SECOND_PRICE_OUT", "3.5")
    monkeypatch.delenv("CACHE_SECONDS", raising=False)
    monkeypatch.setenv("LOG_FILE", str(tmp_path / "env.jsonl"))

    s = Settings.from_env()
    assert s.first_model == "m1"
    assert s.second_model == "m2"
    assert s.first_price_in == 0.5
    assert s.first_price_out == 1.5
    assert s.second_price_in == 2.5
    assert s.second_price_out == 3.5
    assert s.cache_seconds == 3600.0
    assert s.log_file == str(tmp_path / "env.jsonl")
