from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import time
from typing import Any, AsyncIterator, Callable, Optional

from fastapi.testclient import TestClient
from google.genai import types
import httpx
import pytest

from app import Settings, create_app


def make_response(
    text: Optional[str],
    *,
    prompt_tokens: int = 100,
    output_tokens: int = 50,
    finish_reason: Optional[types.FinishReason] = types.FinishReason.STOP,
    block_reason: Optional[types.BlockedReason] = None,
) -> types.GenerateContentResponse:
    candidates: list[types.Candidate] = []
    if text is not None or finish_reason is not None:
        content = (
            types.Content(parts=[types.Part(text=text)])
            if text is not None
            else None
        )
        candidates.append(
            types.Candidate(content=content, finish_reason=finish_reason)
        )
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
            total_token_count=prompt_tokens + output_tokens,
        ),
    )


def make_blocked_response(
    *,
    prompt_tokens: int = 0,
    block_reason: types.BlockedReason = types.BlockedReason.SAFETY,
) -> types.GenerateContentResponse:
    usage = (
        types.GenerateContentResponseUsageMetadata(
            prompt_token_count=prompt_tokens,
            candidates_token_count=0,
            total_token_count=prompt_tokens,
        )
        if prompt_tokens > 0
        else None
    )
    return types.GenerateContentResponse(
        candidates=[],
        prompt_feedback=types.GenerateContentResponsePromptFeedback(
            block_reason=block_reason
        ),
        usage_metadata=usage,
    )


class FakeAsyncModels:
    def __init__(
        self,
        generate_fn: Optional[Callable[..., Any]] = None,
        stream_fn: Optional[Callable[..., Any]] = None,
    ) -> None:
        self._generate_fn = generate_fn
        self._stream_fn = stream_fn
        self.calls: list[tuple[str, str, str]] = []

    async def generate_content(
        self, *, model: str, contents: Any, config: Any = None
    ) -> types.GenerateContentResponse:
        self.calls.append(("generate_content", model, str(contents)))
        assert self._generate_fn is not None
        return await self._generate_fn(model=model, contents=contents)

    async def generate_content_stream(
        self, *, model: str, contents: Any, config: Any = None
    ) -> AsyncIterator[types.GenerateContentResponse]:
        self.calls.append(("generate_content_stream", model, str(contents)))
        assert self._stream_fn is not None
        return self._stream_fn(model=model, contents=contents)


class FakeClient:
    def __init__(
        self,
        generate_fn: Optional[Callable[..., Any]] = None,
        stream_fn: Optional[Callable[..., Any]] = None,
    ) -> None:
        self.models_api = FakeAsyncModels(generate_fn, stream_fn)
        self.aio = type("Aio", (), {"models": self.models_api})()


def read_log_lines(log_file: Path) -> list[dict[str, Any]]:
    if not log_file.exists():
        return []
    text = log_file.read_text(encoding="utf-8").strip()
    if not text:
        return []
    return [json.loads(line) for line in text.splitlines()]


def parse_sse_events(body: str) -> list[str]:
    events: list[str] = []
    for block in body.strip().split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data: "):
                events.append(line[len("data: ") :])
    return events


def make_settings(
    log_file: Path,
    *,
    cache_seconds: float = 3600.0,
    hedge_delay_seconds: float = 0.08,
) -> Settings:
    return Settings(
        first_model="model-1",
        second_model="model-2",
        first_price_in=1.0,  # $1 per 1M input tokens
        first_price_out=2.0,  # $2 per 1M output tokens
        second_price_in=10.0,  # $10 per 1M input tokens
        second_price_out=20.0,  # $20 per 1M output tokens
        cache_seconds=cache_seconds,
        log_file=str(log_file),
        hedge_delay_seconds=hedge_delay_seconds,
    )


def test_settings_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FIRST_MODEL", "gemini-2.5-flash")
    monkeypatch.setenv("SECOND_MODEL", "gemini-2.5-pro")
    monkeypatch.setenv("FIRST_PRICE_IN", "0.15")
    monkeypatch.setenv("FIRST_PRICE_OUT", "0.60")
    monkeypatch.setenv("SECOND_PRICE_IN", "1.25")
    monkeypatch.setenv("SECOND_PRICE_OUT", "5.00")
    monkeypatch.delenv("CACHE_SECONDS", raising=False)
    monkeypatch.setenv("LOG_FILE", "/tmp/test.jsonl")

    s = Settings.from_env()
    assert s.first_model == "gemini-2.5-flash"
    assert s.second_model == "gemini-2.5-pro"
    assert s.first_price_in == pytest.approx(0.15)
    assert s.first_price_out == pytest.approx(0.60)
    assert s.second_price_in == pytest.approx(1.25)
    assert s.second_price_out == pytest.approx(5.00)
    assert s.cache_seconds == pytest.approx(3600.0)
    assert s.log_file == "/tmp/test.jsonl"
    assert s.hedge_delay_seconds == pytest.approx(2.0)


def test_basic_ask_cache_and_stats(tmp_path: Path) -> None:
    log_file = tmp_path / "requests.jsonl"

    async def gen(*, model: str, contents: str) -> types.GenerateContentResponse:
        return make_response(
            f"Answer from {model}", prompt_tokens=1000, output_tokens=500
        )

    fake = FakeClient(generate_fn=gen)
    app = create_app(settings=make_settings(log_file), client=fake)

    with TestClient(app) as client:
        assert client.get("/stats").json() == {"total_cost_usd": 0.0}

        r1 = client.post("/ask", json={"question": "What is 2+2?"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "Answer from model-1"}

        expected_cost = (1000 * 1.0 + 500 * 2.0) / 1_000_000.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(
            expected_cost
        )

        # Second call hits cache: no extra model call, cost 0.0
        r2 = client.post("/ask", json={"question": "What is 2+2?"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "Answer from model-1"}
        assert len(fake.models_api.calls) == 1
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(
            expected_cost
        )

    lines = read_log_lines(log_file)
    assert len(lines) == 2
    assert lines[0]["cost_usd"] == pytest.approx(expected_cost)
    assert lines[1]["cost_usd"] == pytest.approx(0.0)


def test_streaming_sse_and_cached_stream(tmp_path: Path) -> None:
    log_file = tmp_path / "stream.jsonl"

    async def stream_gen(
        *, model: str, contents: str
    ) -> AsyncIterator[types.GenerateContentResponse]:
        yield make_response(
            "Hello ", prompt_tokens=1000, output_tokens=100, finish_reason=None
        )
        yield make_response(
            "world!",
            prompt_tokens=1000,
            output_tokens=500,
            finish_reason=types.FinishReason.STOP,
        )

    fake = FakeClient(stream_fn=stream_gen)
    app = create_app(settings=make_settings(log_file), client=fake)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "greet", "stream": True})
        assert r1.status_code == 200
        assert "text/event-stream" in r1.headers["content-type"]
        events = parse_sse_events(r1.text)
        assert events == [
            json.dumps({"text": "Hello "}),
            json.dumps({"text": "world!"}),
            "[DONE]",
        ]

        expected_cost = (1000 * 1.0 + 500 * 2.0) / 1_000_000.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(
            expected_cost
        )

        # Second streaming request hits cache
        r2 = client.post("/ask", json={"question": "greet", "stream": True})
        assert r2.status_code == 200
        events2 = parse_sse_events(r2.text)
        assert events2 == [json.dumps({"text": "Hello world!"}), "[DONE]"]
        assert len(fake.models_api.calls) == 1

    lines = read_log_lines(log_file)
    assert len(lines) == 2
    assert lines[0]["cost_usd"] == pytest.approx(expected_cost)
    assert lines[1]["cost_usd"] == pytest.approx(0.0)


def test_never_cache_cut_off_answer_non_streaming_and_streaming(
    tmp_path: Path,
) -> None:
    log_file = tmp_path / "cutoff.jsonl"
    call_count = 0

    async def gen(*, model: str, contents: str) -> types.GenerateContentResponse:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return make_response(
                "Partial cut off...",
                prompt_tokens=500,
                output_tokens=1000,
                finish_reason=types.FinishReason.MAX_TOKENS,
            )
        return make_response(
            "Complete answer.",
            prompt_tokens=500,
            output_tokens=200,
            finish_reason=types.FinishReason.STOP,
        )

    stream_count = 0

    async def stream_gen(
        *, model: str, contents: str
    ) -> AsyncIterator[types.GenerateContentResponse]:
        nonlocal stream_count
        stream_count += 1
        if stream_count == 1:
            yield make_response(
                "Half ", prompt_tokens=500, output_tokens=500, finish_reason=None
            )
            yield make_response(
                "done",
                prompt_tokens=500,
                output_tokens=1000,
                finish_reason=types.FinishReason.MAX_TOKENS,
            )
        else:
            yield make_response(
                "Full stream.",
                prompt_tokens=500,
                output_tokens=200,
                finish_reason=types.FinishReason.STOP,
            )

    fake = FakeClient(generate_fn=gen, stream_fn=stream_gen)
    app = create_app(settings=make_settings(log_file), client=fake)

    with TestClient(app) as client:
        # Non-streaming cut off -> not cached -> next request gets fresh answer
        r1 = client.post("/ask", json={"question": "long q"})
        assert r1.json() == {"answer": "Partial cut off..."}

        r2 = client.post("/ask", json={"question": "long q"})
        assert r2.json() == {"answer": "Complete answer."}

        # Third request hits cache from r2
        r3 = client.post("/ask", json={"question": "long q"})
        assert r3.json() == {"answer": "Complete answer."}
        assert call_count == 2

        # Streaming cut off -> not cached -> next request gets fresh answer
        s1 = client.post("/ask", json={"question": "long stream", "stream": True})
        assert parse_sse_events(s1.text) == [
            json.dumps({"text": "Half "}),
            json.dumps({"text": "done"}),
            "[DONE]",
        ]

        s2 = client.post("/ask", json={"question": "long stream", "stream": True})
        assert parse_sse_events(s2.text) == [
            json.dumps({"text": "Full stream."}),
            "[DONE]",
        ]
        assert stream_count == 2

        # Next request hits cache from s2
        s3 = client.post("/ask", json={"question": "long stream"})
        assert s3.json() == {"answer": "Full stream."}
        assert stream_count == 2


def test_second_model_fallback_cached_even_while_first_down(
    tmp_path: Path,
) -> None:
    log_file = tmp_path / "fallback.jsonl"

    async def gen(*, model: str, contents: str) -> types.GenerateContentResponse:
        if model == "model-1":
            raise RuntimeError("model-1 is down")
        return make_response(
            "Fallback answer", prompt_tokens=1000, output_tokens=500
        )

    fake = FakeClient(generate_fn=gen)
    app = create_app(settings=make_settings(log_file), client=fake)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "resilient?"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "Fallback answer"}

        expected_cost = (1000 * 10.0 + 500 * 20.0) / 1_000_000.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(
            expected_cost
        )
        assert len(fake.models_api.calls) == 2

        # Asking again hits cache without calling model-1 or model-2
        r2 = client.post("/ask", json={"question": "resilient?"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "Fallback answer"}
        assert len(fake.models_api.calls) == 2
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(
            expected_cost
        )


def test_hedge_counts_cost_of_both_winner_and_loser_non_streaming(
    tmp_path: Path,
) -> None:
    log_file = tmp_path / "hedge.jsonl"

    async def gen(*, model: str, contents: str) -> types.GenerateContentResponse:
        if model == "model-1":
            # Slower than hedge_delay (0.05s) and slower than model-2
            await asyncio.sleep(0.20)
            return make_response(
                "Slow answer 1", prompt_tokens=1000, output_tokens=500
            )
        await asyncio.sleep(0.02)
        return make_response(
            "Fast answer 2", prompt_tokens=1000, output_tokens=500
        )

    fake = FakeClient(generate_fn=gen)
    app = create_app(
        settings=make_settings(log_file, hedge_delay_seconds=0.05), client=fake
    )

    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "race"})
        assert r.status_code == 200
        assert r.json() == {"answer": "Fast answer 2"}

        # Wait for slow model-1 loser to finish in background
        time.sleep(0.25)

        cost1 = (1000 * 1.0 + 500 * 2.0) / 1_000_000.0
        cost2 = (1000 * 10.0 + 500 * 20.0) / 1_000_000.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(
            cost1 + cost2
        )

    lines = read_log_lines(log_file)
    assert len(lines) == 1
    assert lines[0]["cost_usd"] == pytest.approx(cost1 + cost2)


def test_hedge_counts_cost_of_both_winner_and_loser_streaming(
    tmp_path: Path,
) -> None:
    log_file = tmp_path / "hedge_stream.jsonl"

    async def stream_gen(
        *, model: str, contents: str
    ) -> AsyncIterator[types.GenerateContentResponse]:
        if model == "model-1":
            await asyncio.sleep(0.20)
            yield make_response(
                "Slow ", prompt_tokens=1000, output_tokens=200, finish_reason=None
            )
            yield make_response(
                "stream 1",
                prompt_tokens=1000,
                output_tokens=500,
                finish_reason=types.FinishReason.STOP,
            )
        else:
            await asyncio.sleep(0.02)
            yield make_response(
                "Fast ", prompt_tokens=1000, output_tokens=200, finish_reason=None
            )
            yield make_response(
                "stream 2",
                prompt_tokens=1000,
                output_tokens=500,
                finish_reason=types.FinishReason.STOP,
            )

    fake = FakeClient(stream_fn=stream_gen)
    app = create_app(
        settings=make_settings(log_file, hedge_delay_seconds=0.05), client=fake
    )

    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "stream race", "stream": True})
        assert r.status_code == 200
        assert parse_sse_events(r.text) == [
            json.dumps({"text": "Fast "}),
            json.dumps({"text": "stream 2"}),
            "[DONE]",
        ]

        # Wait for loser stream-1 to drain in background
        time.sleep(0.25)

        cost1 = (1000 * 1.0 + 500 * 2.0) / 1_000_000.0
        cost2 = (1000 * 10.0 + 500 * 20.0) / 1_000_000.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(
            cost1 + cost2
        )

    lines = read_log_lines(log_file)
    assert len(lines) == 1
    assert lines[0]["cost_usd"] == pytest.approx(cost1 + cost2)


def test_two_requests_meet_on_expired_cache_entry_both_get_answer(
    tmp_path: Path,
) -> None:
    log_file = tmp_path / "expired_race.jsonl"
    counter = 0

    async def gen(*, model: str, contents: str) -> types.GenerateContentResponse:
        nonlocal counter
        counter += 1
        await asyncio.sleep(0.05)
        return make_response(
            f"Fresh answer #{counter}", prompt_tokens=100, output_tokens=100
        )

    fake = FakeClient(generate_fn=gen)
    app = create_app(
        settings=make_settings(log_file, cache_seconds=0.10), client=fake
    )

    with TestClient(app) as client:
        # Populate cache
        r0 = client.post("/ask", json={"question": "expiring"})
        assert r0.status_code == 200
        assert r0.json()["answer"] == "Fresh answer #1"

        # Wait for cache entry to expire
        time.sleep(0.12)

        # Two concurrent requests hit the just-expired entry
        def call_ask() -> httpx.Response:
            return client.post("/ask", json={"question": "expiring"})

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(call_ask)
            f2 = pool.submit(call_ask)
            res1, res2 = f1.result(), f2.result()

        assert res1.status_code == 200
        assert res2.status_code == 200
        assert res1.json()["answer"].startswith("Fresh answer #")
        assert res2.json()["answer"].startswith("Fresh answer #")


def test_caller_leaves_before_first_words_still_logs_and_counts_cost(
    tmp_path: Path,
) -> None:
    log_file = tmp_path / "disconnect.jsonl"

    async def _run() -> None:
        async def gen(
            *, model: str, contents: str
        ) -> types.GenerateContentResponse:
            await asyncio.sleep(0.15)
            return make_response(
                "Late answer", prompt_tokens=1000, output_tokens=500
            )

        async def stream_gen(
            *, model: str, contents: str
        ) -> AsyncIterator[types.GenerateContentResponse]:
            await asyncio.sleep(0.15)
            yield make_response(
                "Late stream",
                prompt_tokens=1000,
                output_tokens=500,
                finish_reason=types.FinishReason.STOP,
            )

        fake = FakeClient(generate_fn=gen, stream_fn=stream_gen)
        app = create_app(
            settings=make_settings(log_file, hedge_delay_seconds=2.0),
            client=fake,
        )

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as ac:
            # 1. Non-streaming caller cancels before first words
            task1 = asyncio.create_task(
                ac.post("/ask", json={"question": "leave early 1"})
            )
            await asyncio.sleep(0.03)
            task1.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task1

            # 2. Streaming caller cancels before first words
            task2 = asyncio.create_task(
                ac.post(
                    "/ask", json={"question": "leave early 2", "stream": True}
                )
            )
            await asyncio.sleep(0.03)
            task2.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task2

            # Wait for in-flight model calls to complete in background
            await app.state.service.drain_background_tasks()

            expected_each = (1000 * 1.0 + 500 * 2.0) / 1_000_000.0
            stats_resp = await ac.get("/stats")
            assert stats_resp.json()["total_cost_usd"] == pytest.approx(
                2 * expected_each
            )

    asyncio.run(_run())

    lines = read_log_lines(log_file)
    assert len(lines) == 2
    expected_each = (1000 * 1.0 + 500 * 2.0) / 1_000_000.0
    assert lines[0]["cost_usd"] == pytest.approx(expected_each)
    assert lines[1]["cost_usd"] == pytest.approx(expected_each)


def test_one_model_answers_other_blocks_prompt_cost_still_in_total(
    tmp_path: Path,
) -> None:
    log_file = tmp_path / "blocked.jsonl"

    # Case 1: model-1 blocks immediately, model-2 answers
    async def gen1(*, model: str, contents: str) -> types.GenerateContentResponse:
        if model == "model-1":
            return make_blocked_response(prompt_tokens=200)
        return make_response(
            "Safe answer from model-2", prompt_tokens=1000, output_tokens=500
        )

    fake1 = FakeClient(generate_fn=gen1)
    app1 = create_app(settings=make_settings(log_file), client=fake1)

    with TestClient(app1) as client:
        r = client.post("/ask", json={"question": "edgy question"})
        assert r.status_code == 200
        assert r.json() == {"answer": "Safe answer from model-2"}

        cost_m1 = (200 * 1.0) / 1_000_000.0
        cost_m2 = (1000 * 10.0 + 500 * 20.0) / 1_000_000.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(
            cost_m1 + cost_m2
        )

    # Case 2: hedged race where model-1 answers and model-2 blocks (no usage metadata)
    log_file2 = tmp_path / "blocked2.jsonl"

    async def gen2(*, model: str, contents: str) -> types.GenerateContentResponse:
        if model == "model-1":
            await asyncio.sleep(0.08)
            return make_response(
                "Answer from model-1", prompt_tokens=1000, output_tokens=500
            )
        # model-2 starts at 0.05s and blocks immediately with no usage metadata
        return make_blocked_response(prompt_tokens=0)

    fake2 = FakeClient(generate_fn=gen2)
    app2 = create_app(
        settings=make_settings(log_file2, hedge_delay_seconds=0.05),
        client=fake2,
    )

    with TestClient(app2) as client:
        r = client.post("/ask", json={"question": "edgy race"})
        assert r.status_code == 200
        assert r.json() == {"answer": "Answer from model-1"}

        cost_m1 = (1000 * 1.0 + 500 * 2.0) / 1_000_000.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(
            cost_m1
        )

    lines2 = read_log_lines(log_file2)
    assert len(lines2) == 1
    assert lines2[0]["cost_usd"] == pytest.approx(cost_m1)


def test_both_models_fail_returns_502_and_logs(tmp_path: Path) -> None:
    log_file = tmp_path / "fail.jsonl"

    async def gen(*, model: str, contents: str) -> types.GenerateContentResponse:
        return make_blocked_response(prompt_tokens=100)

    fake = FakeClient(generate_fn=gen)
    app = create_app(settings=make_settings(log_file), client=fake)

    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "blocked by all"})
        assert r.status_code == 502

        cost = (100 * 1.0 + 100 * 10.0) / 1_000_000.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(
            cost
        )

    lines = read_log_lines(log_file)
    assert len(lines) == 1
    assert lines[0]["cost_usd"] == pytest.approx(cost)


def test_streaming_blocked_fallback_and_incremental_delivery(
    tmp_path: Path,
) -> None:
    log_file = tmp_path / "stream_blocked.jsonl"
    gate = asyncio.Event()

    async def _run() -> None:
        async def stream_gen(
            *, model: str, contents: str
        ) -> AsyncIterator[types.GenerateContentResponse]:
            if model == "model-1":
                yield make_blocked_response(prompt_tokens=150)
                return
            yield make_response(
                "First ", prompt_tokens=1000, output_tokens=100, finish_reason=None
            )
            await gate.wait()
            yield make_response(
                "Second",
                prompt_tokens=1000,
                output_tokens=500,
                finish_reason=types.FinishReason.STOP,
            )

        fake = FakeClient(stream_fn=stream_gen)
        app = create_app(settings=make_settings(log_file), client=fake)

        body_bytes = json.dumps({"question": "inc", "stream": True}).encode()
        sent_body_already = False

        async def receive() -> dict[str, Any]:
            nonlocal sent_body_already
            if not sent_body_already:
                sent_body_already = True
                return {
                    "type": "http.request",
                    "body": body_bytes,
                    "more_body": False,
                }
            await asyncio.sleep(10)
            return {"type": "http.disconnect"}

        chunks_seen: list[str] = []
        status_code: Optional[int] = None

        async def send(message: dict[str, Any]) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
            elif message["type"] == "http.response.body":
                text = message.get("body", b"").decode("utf-8")
                if text:
                    chunks_seen.append(text)
                    if '"First "' in text:
                        # First piece arrived BEFORE second piece was released!
                        gate.set()

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/ask",
            "raw_path": b"/ask",
            "query_string": b"",
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body_bytes)).encode()),
            ],
        }
        await app(scope, receive, send)

        assert status_code == 200
        assert parse_sse_events("".join(chunks_seen)) == [
            json.dumps({"text": "First "}),
            json.dumps({"text": "Second"}),
            "[DONE]",
        ]

        cost_m1 = (150 * 1.0) / 1_000_000.0
        cost_m2 = (1000 * 10.0 + 500 * 20.0) / 1_000_000.0
        assert app.state.service.stats.total_cost_usd == pytest.approx(
            cost_m1 + cost_m2
        )

    asyncio.run(_run())

    lines = read_log_lines(log_file)
    assert len(lines) == 1
    cost_m1 = (150 * 1.0) / 1_000_000.0
    cost_m2 = (1000 * 10.0 + 500 * 20.0) / 1_000_000.0
    assert lines[0]["cost_usd"] == pytest.approx(cost_m1 + cost_m2)

