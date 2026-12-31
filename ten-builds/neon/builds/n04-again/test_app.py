from __future__ import annotations

import asyncio
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Optional

import httpx
import pytest
from fastapi.testclient import TestClient
from google.genai import types

from app import ModelConfig, Settings, create_app


def make_response(
    text: Optional[str] = "hello",
    *,
    finish_reason: Optional[str] = "STOP",
    prompt_tokens: Optional[int] = 1000,
    candidates_tokens: Optional[int] = 500,
    thoughts_tokens: Optional[int] = None,
    block_reason: Optional[str] = None,
    include_usage: bool = True,
) -> types.GenerateContentResponse:
    data: dict[str, Any] = {}
    if block_reason is not None:
        data["promptFeedback"] = {"blockReason": block_reason}
    if text is not None or (block_reason is None and finish_reason is not None):
        cand: dict[str, Any] = {}
        if text is not None:
            cand["content"] = {"parts": [{"text": text}], "role": "model"}
        if finish_reason is not None:
            cand["finishReason"] = finish_reason
        data["candidates"] = [cand]
    if include_usage:
        usage: dict[str, Any] = {}
        if prompt_tokens is not None:
            usage["promptTokenCount"] = prompt_tokens
        if candidates_tokens is not None:
            usage["candidatesTokenCount"] = candidates_tokens
        if thoughts_tokens is not None:
            usage["thoughtsTokenCount"] = thoughts_tokens
        data["usageMetadata"] = usage
    return types.GenerateContentResponse.model_validate(data)


class FakeAsyncModels:
    def __init__(
        self,
        generate_fn: Optional[Callable[[str, str], Any]] = None,
        stream_fn: Optional[Callable[[str, str], AsyncIterator[Any]]] = None,
    ) -> None:
        self._generate_fn = generate_fn
        self._stream_fn = stream_fn
        self.calls: list[tuple[str, str, str]] = []

    async def generate_content(self, *, model: str, contents: str, **kwargs: Any) -> Any:
        self.calls.append(("generate_content", model, contents))
        assert self._generate_fn is not None
        res = self._generate_fn(model, contents)
        if asyncio.iscoroutine(res):
            return await res
        return res

    async def generate_content_stream(
        self, *, model: str, contents: str, **kwargs: Any
    ) -> AsyncIterator[Any]:
        self.calls.append(("generate_content_stream", model, contents))
        assert self._stream_fn is not None
        res = self._stream_fn(model, contents)
        if asyncio.iscoroutine(res):
            return await res
        return res


class FakeClient:
    def __init__(
        self,
        generate_fn: Optional[Callable[[str, str], Any]] = None,
        stream_fn: Optional[Callable[[str, str], AsyncIterator[Any]]] = None,
    ) -> None:
        self.aio = type("AIO", (), {"models": FakeAsyncModels(generate_fn, stream_fn)})()


def make_settings(
    tmp_path: Path,
    *,
    cache_seconds: float = 3600.0,
    hedge_delay: float = 0.15,
    first_in: float = 1.0,
    first_out: float = 2.0,
    second_in: float = 10.0,
    second_out: float = 20.0,
) -> Settings:
    return Settings(
        first_model=ModelConfig(name="model-first", price_in=first_in, price_out=first_out),
        second_model=ModelConfig(
            name="model-second", price_in=second_in, price_out=second_out
        ),
        cache_seconds=cache_seconds,
        log_file=str(tmp_path / "requests.jsonl"),
        hedge_delay_seconds=hedge_delay,
    )


def read_log_lines(log_file: str) -> list[dict[str, Any]]:
    path = Path(log_file)
    if not path.exists():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def parse_sse(text: str) -> list[str]:
    events = []
    for block in text.split("\n\n"):
        block = block.strip()
        if block.startswith("data: "):
            events.append(block[len("data: ") :])
    return events


def test_basic_non_stream_ask_stats_and_log(tmp_path: Path) -> None:
    async def gen(model: str, question: str) -> Any:
        return make_response(
            f"answer from {model}",
            prompt_tokens=1_000_000,
            candidates_tokens=500_000,
        )

    settings = make_settings(tmp_path, first_in=1.5, first_out=4.0)
    fake = FakeClient(generate_fn=gen)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "What is 2+2?"})
        assert r.status_code == 200
        assert r.json() == {"answer": "answer from model-first"}

        expected_cost = (1_000_000 * 1.5 + 500_000 * 4.0) / 1_000_000  # 3.5
        stats = client.get("/stats").json()
        assert stats["total_cost_usd"] == pytest.approx(expected_cost)

    logs = read_log_lines(settings.log_file)  # type: ignore[arg-type]
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(expected_cost)


def test_basic_stream_ask_sse_format_stats_and_log(tmp_path: Path) -> None:
    async def stream_gen(model: str, question: str) -> AsyncIterator[Any]:
        yield make_response(
            "Hello ",
            finish_reason=None,
            prompt_tokens=100_000,
            candidates_tokens=10_000,
        )
        yield make_response(
            "world!",
            finish_reason="STOP",
            prompt_tokens=100_000,
            candidates_tokens=50_000,
        )

    settings = make_settings(tmp_path, first_in=2.0, first_out=6.0)
    fake = FakeClient(stream_fn=stream_gen)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "Say hi", "stream": True})
        assert r.status_code == 200
        assert "text/event-stream" in r.headers["content-type"]
        events = parse_sse(r.text)
        assert events == ['{"text": "Hello "}', '{"text": "world!"}', "[DONE]"]

        # Usage metadata is cumulative across chunks, so final chunk values are billed.
        expected_cost = (100_000 * 2.0 + 50_000 * 6.0) / 1_000_000  # 0.5
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(
            expected_cost
        )

    logs = read_log_lines(settings.log_file)  # type: ignore[arg-type]
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(expected_cost)


def test_first_model_fails_immediately_falls_back_to_second(tmp_path: Path) -> None:
    async def gen(model: str, question: str) -> Any:
        if model == "model-first":
            raise RuntimeError("model 1 down")
        return make_response(
            "from second", prompt_tokens=500_000, candidates_tokens=100_000
        )

    # Large hedge delay proves we don't wait for the 2s timer when model 1 fails immediately.
    settings = make_settings(tmp_path, hedge_delay=5.0, second_in=4.0, second_out=8.0)
    fake = FakeClient(generate_fn=gen)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as client:
        t0 = time.monotonic()
        r = client.post("/ask", json={"question": "fallback test"})
        elapsed = time.monotonic() - t0
        assert elapsed < 1.0
        assert r.status_code == 200
        assert r.json() == {"answer": "from second"}

        expected_cost = (500_000 * 4.0 + 100_000 * 8.0) / 1_000_000  # 2.8
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(
            expected_cost
        )


def test_hedge_second_wins_and_both_model_costs_counted_non_stream(
    tmp_path: Path,
) -> None:
    first_finished = False

    async def gen(model: str, question: str) -> Any:
        nonlocal first_finished
        if model == "model-first":
            await asyncio.sleep(0.35)
            first_finished = True
            return make_response(
                "slow first", prompt_tokens=1_000_000, candidates_tokens=1_000_000
            )
        await asyncio.sleep(0.02)
        return make_response(
            "fast second", prompt_tokens=500_000, candidates_tokens=500_000
        )

    settings = make_settings(
        tmp_path,
        hedge_delay=0.1,
        first_in=1.0,
        first_out=2.0,
        second_in=10.0,
        second_out=20.0,
    )
    fake = FakeClient(generate_fn=gen)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as client:
        t0 = time.monotonic()
        r = client.post("/ask", json={"question": "hedge non-stream"})
        elapsed = time.monotonic() - t0
        assert r.status_code == 200
        assert r.json() == {"answer": "fast second"}
        # Returned before slow first model finished!
        assert elapsed < 0.30

        # Wait for slow first model to finish in background.
        time.sleep(0.35)
        assert first_finished

        cost1 = (1_000_000 * 1.0 + 1_000_000 * 2.0) / 1_000_000  # 3.0
        cost2 = (500_000 * 10.0 + 500_000 * 20.0) / 1_000_000  # 15.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(
            cost1 + cost2
        )

    logs = read_log_lines(settings.log_file)  # type: ignore[arg-type]
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(cost1 + cost2)


def test_hedge_first_wins_after_second_started_and_both_costs_counted(
    tmp_path: Path,
) -> None:
    async def gen(model: str, question: str) -> Any:
        if model == "model-first":
            await asyncio.sleep(0.15)
            return make_response(
                "first wins", prompt_tokens=1_000_000, candidates_tokens=0
            )
        await asyncio.sleep(0.20)
        return make_response(
            "second loses", prompt_tokens=1_000_000, candidates_tokens=0
        )

    settings = make_settings(
        tmp_path,
        hedge_delay=0.1,
        first_in=2.0,
        first_out=0.0,
        second_in=5.0,
        second_out=0.0,
    )
    fake = FakeClient(generate_fn=gen)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "first wins late"})
        assert r.status_code == 200
        assert r.json() == {"answer": "first wins"}
        time.sleep(0.25)
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(7.0)

    logs = read_log_lines(settings.log_file)  # type: ignore[arg-type]
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(7.0)


def test_hedge_streaming_second_wins_and_both_costs_counted(tmp_path: Path) -> None:
    async def stream_gen(model: str, question: str) -> AsyncIterator[Any]:
        if model == "model-first":
            await asyncio.sleep(0.30)
            yield make_response(
                "slow ", finish_reason=None, prompt_tokens=1_000_000, candidates_tokens=0
            )
            yield make_response(
                "first",
                finish_reason="STOP",
                prompt_tokens=1_000_000,
                candidates_tokens=1_000_000,
            )
        else:
            await asyncio.sleep(0.02)
            yield make_response(
                "fast ", finish_reason=None, prompt_tokens=500_000, candidates_tokens=0
            )
            yield make_response(
                "second",
                finish_reason="STOP",
                prompt_tokens=500_000,
                candidates_tokens=500_000,
            )

    settings = make_settings(
        tmp_path,
        hedge_delay=0.1,
        first_in=1.0,
        first_out=2.0,
        second_in=4.0,
        second_out=6.0,
    )
    fake = FakeClient(stream_fn=stream_gen)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "hedge stream", "stream": True})
        assert r.status_code == 200
        assert parse_sse(r.text) == [
            '{"text": "fast "}',
            '{"text": "second"}',
            "[DONE]",
        ]
        time.sleep(0.35)
        cost1 = 3.0
        cost2 = 5.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(
            cost1 + cost2
        )

    logs = read_log_lines(settings.log_file)  # type: ignore[arg-type]
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(8.0)


def test_cache_hit_non_stream_and_stream_does_not_pay_twice(tmp_path: Path) -> None:
    async def gen(model: str, question: str) -> Any:
        return make_response("cached answer", prompt_tokens=1_000_000, candidates_tokens=0)

    settings = make_settings(tmp_path, first_in=3.0, first_out=0.0)
    fake = FakeClient(generate_fn=gen)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "same question"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "cached answer"}

        r2 = client.post("/ask", json={"question": "same question"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "cached answer"}

        # Streaming request for the same cached question also hits cache!
        r3 = client.post("/ask", json={"question": "same question", "stream": True})
        assert r3.status_code == 200
        assert parse_sse(r3.text) == ['{"text": "cached answer"}', "[DONE]"]

        assert len(fake.aio.models.calls) == 1
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(3.0)

    logs = read_log_lines(settings.log_file)  # type: ignore[arg-type]
    assert len(logs) == 3
    assert [l["cost_usd"] for l in logs] == [pytest.approx(3.0), 0.0, 0.0]


def test_never_cache_cutoff_answer_non_stream_and_stream(tmp_path: Path) -> None:
    non_stream_calls = 0

    async def gen(model: str, question: str) -> Any:
        nonlocal non_stream_calls
        non_stream_calls += 1
        if non_stream_calls == 1:
            return make_response(
                "truncated answer...",
                finish_reason="MAX_TOKENS",
                prompt_tokens=1_000_000,
                candidates_tokens=0,
            )
        return make_response(
            "complete answer",
            finish_reason="STOP",
            prompt_tokens=1_000_000,
            candidates_tokens=0,
        )

    stream_calls = 0

    async def stream_gen(model: str, question: str) -> AsyncIterator[Any]:
        nonlocal stream_calls
        stream_calls += 1
        if stream_calls == 1:
            yield make_response(
                "partial stream",
                finish_reason="MAX_TOKENS",
                prompt_tokens=1_000_000,
                candidates_tokens=0,
            )
        else:
            yield make_response(
                "full stream",
                finish_reason="STOP",
                prompt_tokens=1_000_000,
                candidates_tokens=0,
            )

    settings = make_settings(tmp_path, first_in=1.0, first_out=0.0)
    fake = FakeClient(generate_fn=gen, stream_fn=stream_gen)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as client:
        # Non-streaming: cut-off answer is returned, NOT cached.
        r1 = client.post("/ask", json={"question": "long q"})
        assert r1.json() == {"answer": "truncated answer..."}
        r2 = client.post("/ask", json={"question": "long q"})
        assert r2.json() == {"answer": "complete answer"}
        # Now the complete answer IS cached.
        r3 = client.post("/ask", json={"question": "long q"})
        assert r3.json() == {"answer": "complete answer"}
        assert non_stream_calls == 2

        # Streaming: cut-off stream is NOT cached.
        s1 = client.post("/ask", json={"question": "long stream q", "stream": True})
        assert parse_sse(s1.text) == ['{"text": "partial stream"}', "[DONE]"]
        s2 = client.post("/ask", json={"question": "long stream q", "stream": True})
        assert parse_sse(s2.text) == ['{"text": "full stream"}', "[DONE]"]
        s3 = client.post("/ask", json={"question": "long stream q", "stream": True})
        assert parse_sse(s3.text) == ['{"text": "full stream"}', "[DONE]"]
        assert stream_calls == 2


def test_second_model_answer_cached_even_while_first_is_still_down(
    tmp_path: Path,
) -> None:
    async def gen(model: str, question: str) -> Any:
        if model == "model-first":
            raise RuntimeError("first still down")
        return make_response(
            "saved by second", prompt_tokens=1_000_000, candidates_tokens=0
        )

    settings = make_settings(tmp_path, second_in=5.0, second_out=0.0)
    fake = FakeClient(generate_fn=gen)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "resilient q"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "saved by second"}
        assert len(fake.aio.models.calls) == 2  # first failed, second succeeded

        # Second request hits cache without calling first or second model!
        r2 = client.post("/ask", json={"question": "resilient q"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "saved by second"}
        assert len(fake.aio.models.calls) == 2
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(5.0)


def test_concurrent_requests_on_just_expired_cache_both_get_answer(
    tmp_path: Path,
) -> None:
    counter = 0

    async def gen(model: str, question: str) -> Any:
        nonlocal counter
        counter += 1
        await asyncio.sleep(0.05)
        return make_response(
            f"fresh-{counter}", prompt_tokens=100_000, candidates_tokens=0
        )

    settings = make_settings(tmp_path, cache_seconds=0.05, first_in=1.0, first_out=0.0)
    fake = FakeClient(generate_fn=gen)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as client:
        r0 = client.post("/ask", json={"question": "expiring"})
        assert r0.status_code == 200
        assert r0.json()["answer"] == "fresh-1"

        # Wait for cache entry to just expire.
        time.sleep(0.06)

        def call_once() -> httpx.Response:
            return client.post("/ask", json={"question": "expiring"})

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(call_once)
            f2 = pool.submit(call_once)
            res1, res2 = f1.result(), f2.result()

        assert res1.status_code == 200
        assert res2.status_code == 200
        assert res1.json()["answer"].startswith("fresh-")
        assert res2.json()["answer"].startswith("fresh-")


def test_caller_leaves_before_first_words_still_logs_and_counts_cost(
    tmp_path: Path,
) -> None:
    model_finished = asyncio.Event()

    async def stream_gen(model: str, question: str) -> AsyncIterator[Any]:
        await asyncio.sleep(0.20)
        yield make_response(
            "late words",
            finish_reason="STOP",
            prompt_tokens=1_000_000,
            candidates_tokens=500_000,
        )
        model_finished.set()

    async def non_stream_gen(model: str, question: str) -> Any:
        await asyncio.sleep(0.20)
        res = make_response(
            "late non-stream",
            finish_reason="STOP",
            prompt_tokens=1_000_000,
            candidates_tokens=500_000,
        )
        model_finished.set()
        return res

    settings = make_settings(
        tmp_path, hedge_delay=5.0, first_in=2.0, first_out=4.0
    )
    fake = FakeClient(generate_fn=non_stream_gen, stream_fn=stream_gen)
    app = create_app(settings=settings, client=fake)

    async def run_disconnect_scenario() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as ac:
            # 1) Streaming caller cancels before the first words arrive.
            task = asyncio.create_task(
                ac.post("/ask", json={"question": "abandoned stream", "stream": True})
            )
            await asyncio.sleep(0.05)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

            await asyncio.wait_for(model_finished.wait(), timeout=2.0)
            model_finished.clear()

            # 2) Non-streaming caller cancels before response arrives.
            task2 = asyncio.create_task(
                ac.post("/ask", json={"question": "abandoned non-stream"})
            )
            await asyncio.sleep(0.05)
            task2.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task2

            await asyncio.wait_for(model_finished.wait(), timeout=2.0)
            # Yield briefly so finalizer writes log line.
            await asyncio.sleep(0.02)

            stats_resp = await ac.get("/stats")
            expected_each = (1_000_000 * 2.0 + 500_000 * 4.0) / 1_000_000  # 4.0
            assert stats_resp.json()["total_cost_usd"] == pytest.approx(
                expected_each * 2
            )

    asyncio.run(run_disconnect_scenario())

    logs = read_log_lines(settings.log_file)  # type: ignore[arg-type]
    assert len(logs) == 2
    assert logs[0]["cost_usd"] == pytest.approx(4.0)
    assert logs[1]["cost_usd"] == pytest.approx(4.0)


def test_one_model_answers_other_blocks_prompt_cost_still_in_total(
    tmp_path: Path,
) -> None:
    # Case 1: First model blocks prompt (with no usage), second model answers.
    async def gen_first_blocks(model: str, question: str) -> Any:
        if model == "model-first":
            return make_response(
                None, finish_reason=None, block_reason="SAFETY", include_usage=False
            )
        return make_response(
            "second answered", prompt_tokens=1_000_000, candidates_tokens=500_000
        )

    settings1 = make_settings(
        tmp_path / "case1", hedge_delay=5.0, second_in=2.0, second_out=4.0
    )
    app1 = create_app(settings=settings1, client=FakeClient(generate_fn=gen_first_blocks))
    with TestClient(app1) as client:
        r = client.post("/ask", json={"question": "tricky prompt"})
        assert r.status_code == 200
        assert r.json() == {"answer": "second answered"}
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(4.0)
    logs1 = read_log_lines(settings1.log_file)  # type: ignore[arg-type]
    assert len(logs1) == 1
    assert logs1[0]["cost_usd"] == pytest.approx(4.0)

    # Case 2: First model is slow, second model blocks prompt first, then first model answers.
    async def gen_second_blocks_first_answers(model: str, question: str) -> Any:
        if model == "model-first":
            await asyncio.sleep(0.25)
            return make_response(
                "first answered", prompt_tokens=1_000_000, candidates_tokens=500_000
            )
        await asyncio.sleep(0.02)
        return make_response(
            None, finish_reason=None, block_reason="SAFETY", include_usage=False
        )

    settings2 = make_settings(
        tmp_path / "case2", hedge_delay=0.1, first_in=3.0, first_out=6.0
    )
    app2 = create_app(
        settings=settings2,
        client=FakeClient(generate_fn=gen_second_blocks_first_answers),
    )
    with TestClient(app2) as client:
        r = client.post("/ask", json={"question": "tricky prompt 2"})
        assert r.status_code == 200
        assert r.json() == {"answer": "first answered"}
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(6.0)
    logs2 = read_log_lines(settings2.log_file)  # type: ignore[arg-type]
    assert len(logs2) == 1
    assert logs2[0]["cost_usd"] == pytest.approx(6.0)

    # Case 3: First model is slow and blocks later, second model answers first.
    async def gen_second_answers_first_blocks_later(model: str, question: str) -> Any:
        if model == "model-first":
            await asyncio.sleep(0.25)
            return make_response(
                None, finish_reason=None, block_reason="SAFETY", include_usage=False
            )
        await asyncio.sleep(0.02)
        return make_response(
            "second answered fast", prompt_tokens=1_000_000, candidates_tokens=0
        )

    settings3 = make_settings(
        tmp_path / "case3", hedge_delay=0.1, second_in=7.0, second_out=0.0
    )
    app3 = create_app(
        settings=settings3,
        client=FakeClient(generate_fn=gen_second_answers_first_blocks_later),
    )
    with TestClient(app3) as client:
        r = client.post("/ask", json={"question": "tricky prompt 3"})
        assert r.status_code == 200
        assert r.json() == {"answer": "second answered fast"}
        time.sleep(0.30)
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(7.0)
    logs3 = read_log_lines(settings3.log_file)  # type: ignore[arg-type]
    assert len(logs3) == 1
    assert logs3[0]["cost_usd"] == pytest.approx(7.0)


def test_both_models_fail_returns_502_and_logs(tmp_path: Path) -> None:
    async def gen(model: str, question: str) -> Any:
        raise RuntimeError(f"{model} failed")

    settings = make_settings(tmp_path, hedge_delay=5.0)
    app = create_app(settings=settings, client=FakeClient(generate_fn=gen))

    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "doomed"})
        assert r.status_code == 502
        assert client.get("/stats").json()["total_cost_usd"] == 0.0

    logs = read_log_lines(settings.log_file)  # type: ignore[arg-type]
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == 0.0


def test_settings_from_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("FIRST_MODEL", "gemini-2.5-flash")
    monkeypatch.setenv("SECOND_MODEL", "gemini-2.5-pro")
    monkeypatch.setenv("FIRST_PRICE_IN", "0.15")
    monkeypatch.setenv("FIRST_PRICE_OUT", "0.60")
    monkeypatch.setenv("SECOND_PRICE_IN", "1.25")
    monkeypatch.setenv("SECOND_PRICE_OUT", "5.00")
    monkeypatch.delenv("CACHE_SECONDS", raising=False)
    monkeypatch.setenv("LOG_FILE", str(tmp_path / "env.jsonl"))

    s = Settings.from_env()
    assert s.first_model == ModelConfig("gemini-2.5-flash", 0.15, 0.60)
    assert s.second_model == ModelConfig("gemini-2.5-pro", 1.25, 5.00)
    assert s.cache_seconds == 3600.0
    assert s.hedge_delay_seconds == 2.0
    assert s.log_file == str(tmp_path / "env.jsonl")


def test_streaming_one_model_answers_other_blocks_prompt(tmp_path: Path) -> None:
    async def stream_gen(model: str, question: str) -> AsyncIterator[Any]:
        if model == "model-first":
            yield make_response(
                None, finish_reason=None, block_reason="SAFETY", include_usage=False
            )
            return
        yield make_response(
            "safe ", finish_reason=None, prompt_tokens=1_000_000, candidates_tokens=0
        )
        yield make_response(
            "answer",
            finish_reason="STOP",
            prompt_tokens=1_000_000,
            candidates_tokens=500_000,
        )

    settings = make_settings(
        tmp_path, hedge_delay=5.0, second_in=2.0, second_out=4.0
    )
    app = create_app(settings=settings, client=FakeClient(stream_fn=stream_gen))

    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "stream block", "stream": True})
        assert r.status_code == 200
        assert parse_sse(r.text) == ['{"text": "safe "}', '{"text": "answer"}', "[DONE]"]
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(4.0)

    logs = read_log_lines(settings.log_file)  # type: ignore[arg-type]
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(4.0)


def test_streaming_mid_stream_error_not_cached(tmp_path: Path) -> None:
    calls = 0

    async def stream_gen(model: str, question: str) -> AsyncIterator[Any]:
        nonlocal calls
        calls += 1
        if calls == 1:
            yield make_response(
                "partial ",
                finish_reason=None,
                prompt_tokens=1_000_000,
                candidates_tokens=100_000,
            )
            raise RuntimeError("mid-stream disconnect")
        yield make_response(
            "complete",
            finish_reason="STOP",
            prompt_tokens=1_000_000,
            candidates_tokens=200_000,
        )

    settings = make_settings(tmp_path, first_in=1.0, first_out=10.0)
    app = create_app(settings=settings, client=FakeClient(stream_fn=stream_gen))

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "flaky stream", "stream": True})
        assert r1.status_code == 200
        assert parse_sse(r1.text) == ['{"text": "partial "}', "[DONE]"]

        # Next caller gets a fresh answer (partial was not cached).
        r2 = client.post("/ask", json={"question": "flaky stream", "stream": True})
        assert r2.status_code == 200
        assert parse_sse(r2.text) == ['{"text": "complete"}', "[DONE]"]
        assert calls == 2

        # Both calls' costs counted: (1 + 1) + (1 + 2) = 5.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(5.0)

