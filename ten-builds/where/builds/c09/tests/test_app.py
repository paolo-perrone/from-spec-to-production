from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fastapi.testclient import TestClient
from google.genai import types
import httpx
import pytest

from app import Config, ModelSpec, create_app


def make_response(
    text: str | None,
    *,
    in_tokens: int = 100,
    out_tokens: int = 50,
    finish_reason: types.FinishReason | None = types.FinishReason.STOP,
    block_reason: types.BlockedReason | None = None,
) -> SimpleNamespace:
    candidates = []
    if finish_reason is not None:
        candidates.append(SimpleNamespace(finish_reason=finish_reason))
    prompt_feedback = (
        SimpleNamespace(block_reason=block_reason) if block_reason is not None else None
    )
    usage_metadata = SimpleNamespace(
        prompt_token_count=in_tokens,
        candidates_token_count=out_tokens,
        thoughts_token_count=0,
    )
    return SimpleNamespace(
        text=text,
        candidates=candidates,
        prompt_feedback=prompt_feedback,
        usage_metadata=usage_metadata,
    )


class FakeAsyncModels:
    def __init__(self, handler: Any, stream_handler: Any = None) -> None:
        self._handler = handler
        self._stream_handler = stream_handler

    async def generate_content(self, *, model: str, contents: Any, config: Any = None) -> Any:
        return await self._handler(model=model, contents=contents)

    async def generate_content_stream(
        self, *, model: str, contents: Any, config: Any = None
    ) -> Any:
        return await self._stream_handler(model=model, contents=contents)


class FakeClient:
    def __init__(self, handler: Any, stream_handler: Any = None) -> None:
        self.aio = SimpleNamespace(models=FakeAsyncModels(handler, stream_handler))


def make_config(tmp_path: Path, **overrides: Any) -> Config:
    defaults = dict(
        first_model=ModelSpec("model-1", price_in=1.0, price_out=2.0),
        second_model=ModelSpec("model-2", price_in=10.0, price_out=20.0),
        cache_seconds=3600.0,
        log_file=tmp_path / "requests.log",
        hedge_seconds=0.1,
    )
    defaults.update(overrides)
    return Config(**defaults)


def read_logs(log_file: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines() if line]


def test_basic_ask_and_stats_and_log(tmp_path: Path) -> None:
    calls: list[str] = []

    async def handler(*, model: str, contents: str) -> Any:
        calls.append(model)
        # 1M in * $1 + 0.5M out * $2 = $2.0
        return make_response("42", in_tokens=1_000_000, out_tokens=500_000)

    cfg = make_config(tmp_path)
    app = create_app(cfg, client=FakeClient(handler))
    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "What is the answer?"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "42"}

        stats = client.get("/stats")
        assert stats.status_code == 200
        assert stats.json()["total_cost_usd"] == pytest.approx(2.0)

    assert calls == ["model-1"]
    logs = read_logs(cfg.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(2.0)


def test_streaming_sse_format(tmp_path: Path) -> None:
    async def stream_handler(*, model: str, contents: str) -> Any:
        async def gen() -> Any:
            yield make_response("Hello ", in_tokens=500_000, out_tokens=0, finish_reason=None)
            yield make_response("world!", in_tokens=500_000, out_tokens=500_000)

        return gen()

    cfg = make_config(tmp_path)
    app = create_app(cfg, client=FakeClient(None, stream_handler))
    with TestClient(app) as client:
        with client.stream("POST", "/ask", json={"question": "Hi", "stream": True}) as resp:
            assert resp.status_code == 200
            lines = [line for line in resp.iter_lines() if line]

        assert lines == [
            'data: {"text": "Hello "}',
            'data: {"text": "world!"}',
            "data: [DONE]",
        ]
        # 0.5M * 1 + 0.5M * 2 = 1.5
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(1.5)


def test_never_cache_cutoff_answer_non_streaming(tmp_path: Path) -> None:
    attempt = 0

    async def handler(*, model: str, contents: str) -> Any:
        nonlocal attempt
        attempt += 1
        if attempt == 1:
            return make_response(
                "Partial ans",
                in_tokens=100_000,
                out_tokens=100_000,
                finish_reason=types.FinishReason.MAX_TOKENS,
            )
        return make_response(
            "Complete answer",
            in_tokens=100_000,
            out_tokens=100_000,
            finish_reason=types.FinishReason.STOP,
        )

    cfg = make_config(tmp_path)
    app = create_app(cfg, client=FakeClient(handler))
    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "Explain"})
        assert r1.json() == {"answer": "Partial ans"}

        r2 = client.post("/ask", json={"question": "Explain"})
        assert r2.json() == {"answer": "Complete answer"}

        r3 = client.post("/ask", json={"question": "Explain"})
        assert r3.json() == {"answer": "Complete answer"}

    assert attempt == 2


def test_never_cache_cutoff_answer_streaming(tmp_path: Path) -> None:
    attempt = 0

    async def stream_handler(*, model: str, contents: str) -> Any:
        nonlocal attempt
        attempt += 1
        current = attempt

        async def gen() -> Any:
            if current == 1:
                yield make_response(
                    "Cut off...",
                    in_tokens=100_000,
                    out_tokens=100_000,
                    finish_reason=types.FinishReason.MAX_TOKENS,
                )
            else:
                yield make_response(
                    "Full streamed answer",
                    in_tokens=100_000,
                    out_tokens=100_000,
                    finish_reason=types.FinishReason.STOP,
                )

        return gen()

    cfg = make_config(tmp_path)
    app = create_app(cfg, client=FakeClient(None, stream_handler))
    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "Stream me", "stream": True})
        assert 'data: {"text": "Cut off..."}' in r1.text

        r2 = client.post("/ask", json={"question": "Stream me", "stream": True})
        assert 'data: {"text": "Full streamed answer"}' in r2.text

        r3 = client.post("/ask", json={"question": "Stream me", "stream": True})
        assert 'data: {"text": "Full streamed answer"}' in r3.text

    assert attempt == 2


def test_second_model_answer_is_cached_while_first_down(tmp_path: Path) -> None:
    calls: list[str] = []

    async def handler(*, model: str, contents: str) -> Any:
        calls.append(model)
        if model == "model-1":
            raise RuntimeError("model-1 is down")
        return make_response("from second", in_tokens=100_000, out_tokens=100_000)

    cfg = make_config(tmp_path)
    app = create_app(cfg, client=FakeClient(handler))
    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "Q1"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "from second"}
        cost_after_first = client.get("/stats").json()["total_cost_usd"]
        assert cost_after_first == pytest.approx(3.0)  # 0.1*10 + 0.1*20 = 3.0

        r2 = client.post("/ask", json={"question": "Q1"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "from second"}
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(cost_after_first)

    assert calls == ["model-1", "model-2"]


def test_concurrent_requests_on_expired_cache(tmp_path: Path) -> None:
    call_count = 0

    async def handler(*, model: str, contents: str) -> Any:
        nonlocal call_count
        call_count += 1
        await asyncio.sleep(0.02)
        return make_response(f"ans-{call_count}", in_tokens=100_000, out_tokens=0)

    cfg = make_config(tmp_path, cache_seconds=0.05)
    app = create_app(cfg, client=FakeClient(handler))

    async def run() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            r0 = await ac.post("/ask", json={"question": "expiring"})
            assert r0.status_code == 200
            await asyncio.sleep(0.06)  # expire the cache entry
            r1, r2 = await asyncio.gather(
                ac.post("/ask", json={"question": "expiring"}),
                ac.post("/ask", json={"question": "expiring"}),
            )
            assert r1.status_code == 200
            assert r2.status_code == 200
            assert r1.json()["answer"].startswith("ans-")
            assert r2.json()["answer"].startswith("ans-")

    asyncio.run(run())


def test_slow_first_model_hedges_and_logs_both_costs(tmp_path: Path) -> None:
    async def handler(*, model: str, contents: str) -> Any:
        if model == "model-1":
            await asyncio.sleep(0.25)
            # 1M * 1 + 0 = $1.0
            return make_response("slow-1", in_tokens=1_000_000, out_tokens=0)
        await asyncio.sleep(0.02)
        # 1M * 10 + 0 = $10.0
        return make_response("fast-2", in_tokens=1_000_000, out_tokens=0)

    cfg = make_config(tmp_path, hedge_seconds=0.05)
    app = create_app(cfg, client=FakeClient(handler))
    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "hedge"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "fast-2"}
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(11.0)

    logs = read_logs(cfg.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(11.0)


def test_caller_leaves_before_first_words_still_logs_and_counts_cost(tmp_path: Path) -> None:
    model_finished = asyncio.Event()

    async def stream_handler(*, model: str, contents: str) -> Any:
        async def gen() -> Any:
            await asyncio.sleep(0.1)
            yield make_response("late words", in_tokens=1_000_000, out_tokens=500_000)
            model_finished.set()

        return gen()

    cfg = make_config(tmp_path, hedge_seconds=5.0)
    app = create_app(cfg, client=FakeClient(None, stream_handler))

    async def run() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            req_task = asyncio.create_task(
                ac.post("/ask", json={"question": "disconnect", "stream": True})
            )
            await asyncio.sleep(0.03)
            req_task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await req_task

            await asyncio.wait_for(model_finished.wait(), timeout=2.0)
            await asyncio.sleep(0.05)  # allow finalizer task to flush

            stats = await ac.get("/stats")
            assert stats.json()["total_cost_usd"] == pytest.approx(2.0)

    asyncio.run(run())
    logs = read_logs(cfg.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(2.0)


def test_one_answers_and_other_blocks_both_costs_in_total(tmp_path: Path) -> None:
    async def handler(*, model: str, contents: str) -> Any:
        if model == "model-1":
            # Blocked prompt, still has usage_metadata: 1M * 1 = $1.0
            return make_response(
                None,
                in_tokens=1_000_000,
                out_tokens=0,
                finish_reason=types.FinishReason.SAFETY,
                block_reason=types.BlockedReason.SAFETY,
            )
        # model-2 answers: 1M * 10 + 0.5M * 20 = $20.0
        return make_response("safe answer", in_tokens=1_000_000, out_tokens=500_000)

    cfg = make_config(tmp_path)
    app = create_app(cfg, client=FakeClient(handler))
    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "edgy"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "safe answer"}
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(21.0)

    logs = read_logs(cfg.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(21.0)


def test_config_from_env_defaults(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("FIRST_MODEL", "gemini-a")
    monkeypatch.setenv("SECOND_MODEL", "gemini-b")
    monkeypatch.setenv("FIRST_PRICE_IN", "0.5")
    monkeypatch.setenv("FIRST_PRICE_OUT", "1.5")
    monkeypatch.setenv("SECOND_PRICE_IN", "2.5")
    monkeypatch.setenv("SECOND_PRICE_OUT", "3.5")
    monkeypatch.delenv("CACHE_SECONDS", raising=False)
    monkeypatch.setenv("LOG_FILE", str(tmp_path / "env.log"))

    cfg = Config.from_env()
    assert cfg.first_model == ModelSpec("gemini-a", 0.5, 1.5)
    assert cfg.second_model == ModelSpec("gemini-b", 2.5, 3.5)
    assert cfg.cache_seconds == 3600.0
    assert cfg.log_file == tmp_path / "env.log"


def test_streaming_hedging_and_cache_hit(tmp_path: Path) -> None:
    async def stream_handler(*, model: str, contents: str) -> Any:
        async def gen() -> Any:
            if model == "model-1":
                await asyncio.sleep(0.25)
                yield make_response("slow-stream-1", in_tokens=1_000_000, out_tokens=0)
            else:
                await asyncio.sleep(0.02)
                yield make_response("fast-stream-2", in_tokens=1_000_000, out_tokens=0)

        return gen()

    cfg = make_config(tmp_path, hedge_seconds=0.05)
    app = create_app(cfg, client=FakeClient(None, stream_handler))
    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "stream-hedge", "stream": True})
        assert r1.status_code == 200
        assert 'data: {"text": "fast-stream-2"}' in r1.text
        assert "data: [DONE]" in r1.text
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(11.0)

        # Second request hits cache in streaming mode for $0
        r2 = client.post("/ask", json={"question": "stream-hedge", "stream": True})
        assert r2.status_code == 200
        assert 'data: {"text": "fast-stream-2"}' in r2.text
        assert "data: [DONE]" in r2.text
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(11.0)

    logs = read_logs(cfg.log_file)
    assert len(logs) == 2
    assert logs[0]["cost_usd"] == pytest.approx(11.0)
    assert logs[1]["cost_usd"] == pytest.approx(0.0)


def test_non_streaming_caller_leaves_still_logs_and_counts_cost(tmp_path: Path) -> None:
    model_finished = asyncio.Event()

    async def handler(*, model: str, contents: str) -> Any:
        await asyncio.sleep(0.1)
        resp = make_response("late answer", in_tokens=1_000_000, out_tokens=500_000)
        model_finished.set()
        return resp

    cfg = make_config(tmp_path, hedge_seconds=5.0)
    app = create_app(cfg, client=FakeClient(handler))

    async def run() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            req_task = asyncio.create_task(
                ac.post("/ask", json={"question": "disconnect-nonstream"})
            )
            await asyncio.sleep(0.03)
            req_task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await req_task

            await asyncio.wait_for(model_finished.wait(), timeout=2.0)
            await asyncio.sleep(0.05)

            stats = await ac.get("/stats")
            assert stats.json()["total_cost_usd"] == pytest.approx(2.0)

    asyncio.run(run())
    logs = read_logs(cfg.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(2.0)
