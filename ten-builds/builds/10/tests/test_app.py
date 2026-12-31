from __future__ import annotations

import asyncio
import json
import os
import time
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from google.genai import types

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import AnswerService, create_app


def make_response(
    text: str | None,
    *,
    in_tokens: int = 100,
    out_tokens: int = 50,
    finish_reason: types.FinishReason = types.FinishReason.STOP,
    block_reason: Any = None,
    empty_candidates: bool = False,
) -> types.GenerateContentResponse:
    candidates = []
    if not empty_candidates:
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
            prompt_token_count=in_tokens,
            candidates_token_count=out_tokens,
        ),
    )


@dataclass
class FakeCallConfig:
    delay: float = 0.0
    error: Exception | None = None
    response: types.GenerateContentResponse | None = None
    stream_chunks: list[tuple[float, types.GenerateContentResponse]] | None = None
    stream_error_after_chunks: Exception | None = None


class FakeModels:
    def __init__(self, handler):
        self._handler = handler
        self.calls: list[tuple[str, str, str]] = []

    async def generate_content(self, *, model: str, contents: str, **kwargs) -> types.GenerateContentResponse:
        self.calls.append(("generate_content", model, contents))
        cfg: FakeCallConfig = self._handler(model, contents, False)
        if cfg.delay > 0:
            await asyncio.sleep(cfg.delay)
        if cfg.error is not None:
            raise cfg.error
        assert cfg.response is not None
        return cfg.response

    async def generate_content_stream(self, *, model: str, contents: str, **kwargs):
        self.calls.append(("generate_content_stream", model, contents))
        cfg: FakeCallConfig = self._handler(model, contents, True)
        if cfg.delay > 0:
            await asyncio.sleep(cfg.delay)
        if cfg.error is not None:
            raise cfg.error

        async def _gen():
            assert cfg.stream_chunks is not None
            for chunk_delay, chunk in cfg.stream_chunks:
                if chunk_delay > 0:
                    await asyncio.sleep(chunk_delay)
                yield chunk
            if cfg.stream_error_after_chunks is not None:
                raise cfg.stream_error_after_chunks

        return _gen()


class FakeAio:
    def __init__(self, models: FakeModels):
        self.models = models


class FakeClient:
    def __init__(self, handler):
        self.models = FakeModels(handler)
        self.aio = FakeAio(self.models)


def read_logs(log_path: str) -> list[dict[str, Any]]:
    with open(log_path, "r", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def make_service(tmp_path, handler, **kwargs) -> tuple[AnswerService, FakeClient, str]:
    log_file = str(tmp_path / "requests.jsonl")
    client = FakeClient(handler)
    defaults = dict(
        client=client,
        first_model="model-1",
        second_model="model-2",
        first_price_in=1.0,
        first_price_out=2.0,
        second_price_in=3.0,
        second_price_out=6.0,
        cache_seconds=3600.0,
        log_file=log_file,
        hedge_delay=0.1,
    )
    defaults.update(kwargs)
    svc = AnswerService(**defaults)
    return svc, client, log_file


def test_non_stream_basic_cost_and_log(tmp_path):
    def handler(model, q, stream):
        return FakeCallConfig(response=make_response("42", in_tokens=1_000_000, out_tokens=500_000))

    svc, client, log_file = make_service(tmp_path, handler)
    app = create_app(svc)
    with TestClient(app) as c:
        r = c.post("/ask", json={"question": "What is the answer?"})
        assert r.status_code == 200
        assert r.json() == {"answer": "42"}

        # Expected cost: 1M * 1.0 + 0.5M * 2.0 = 2.0
        stats = c.get("/stats").json()
        assert stats["total_cost_usd"] == pytest.approx(2.0)

    logs = read_logs(log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(2.0)
    assert logs[0]["model"] == "model-1"
    assert logs[0]["cached"] is False


def test_stream_basic_sse(tmp_path):
    def handler(model, q, stream):
        return FakeCallConfig(
            stream_chunks=[
                (0.0, make_response("Hello ", in_tokens=0, out_tokens=0, finish_reason=types.FinishReason.FINISH_REASON_UNSPECIFIED)),
                (0.0, make_response("world!", in_tokens=500_000, out_tokens=250_000, finish_reason=types.FinishReason.STOP)),
            ]
        )

    svc, client, log_file = make_service(tmp_path, handler)
    app = create_app(svc)
    with TestClient(app) as c:
        with c.stream("POST", "/ask", json={"question": "hi", "stream": True}) as resp:
            assert resp.status_code == 200
            lines = [line for line in resp.iter_lines() if line]
        assert lines == [
            'data: {"text": "Hello "}',
            'data: {"text": "world!"}',
            "data: [DONE]",
        ]
        # 0.5M * 1.0 + 0.25M * 2.0 = 1.0
        assert c.get("/stats").json()["total_cost_usd"] == pytest.approx(1.0)

    logs = read_logs(log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(1.0)
    assert logs[0]["stream"] is True


def test_fallback_on_first_model_failure_and_caches_second_model(tmp_path):
    first_down = True

    def handler(model, q, stream):
        if model == "model-1":
            return FakeCallConfig(error=RuntimeError("model-1 down"))
        return FakeCallConfig(response=make_response("from-model-2", in_tokens=1_000_000, out_tokens=1_000_000))

    svc, client, log_file = make_service(tmp_path, handler)
    app = create_app(svc)
    with TestClient(app) as c:
        r1 = c.post("/ask", json={"question": "same question"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "from-model-2"}
        # model-2 cost: 1M * 3.0 + 1M * 6.0 = 9.0
        assert c.get("/stats").json()["total_cost_usd"] == pytest.approx(9.0)

        # Asking again while model-1 is still down hits cache and pays 0
        calls_before = len(client.models.calls)
        r2 = c.post("/ask", json={"question": "same question"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "from-model-2"}
        assert len(client.models.calls) == calls_before
        assert c.get("/stats").json()["total_cost_usd"] == pytest.approx(9.0)

    logs = read_logs(log_file)
    assert len(logs) == 2
    assert logs[0]["cost_usd"] == pytest.approx(9.0)
    assert logs[1]["cost_usd"] == pytest.approx(0.0)
    assert logs[1]["cached"] is True


def test_hedging_slow_first_model_counts_both_costs_non_stream(tmp_path):
    def handler(model, q, stream):
        if model == "model-1":
            return FakeCallConfig(
                delay=0.25,
                response=make_response("slow-1", in_tokens=1_000_000, out_tokens=0),
            )
        return FakeCallConfig(
            delay=0.01,
            response=make_response("fast-2", in_tokens=1_000_000, out_tokens=0),
        )

    svc, client, log_file = make_service(tmp_path, handler, hedge_delay=0.05)
    app = create_app(svc)
    with TestClient(app) as c:
        r = c.post("/ask", json={"question": "hedge?"})
        assert r.status_code == 200
        assert r.json() == {"answer": "fast-2"}
        # Wait for slow model-1 to finish in background
        time.sleep(0.3)
        # model-1: 1.0, model-2: 3.0 -> total 4.0
        assert c.get("/stats").json()["total_cost_usd"] == pytest.approx(4.0)

    logs = read_logs(log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(4.0)
    assert logs[0]["model"] == "model-2"


def test_hedging_slow_first_model_counts_both_costs_stream(tmp_path):
    def handler(model, q, stream):
        if model == "model-1":
            return FakeCallConfig(
                delay=0.25,
                stream_chunks=[(0.0, make_response("slow-1", in_tokens=1_000_000, out_tokens=0))],
            )
        return FakeCallConfig(
            delay=0.01,
            stream_chunks=[(0.0, make_response("fast-2", in_tokens=1_000_000, out_tokens=0))],
        )

    svc, client, log_file = make_service(tmp_path, handler, hedge_delay=0.05)
    app = create_app(svc)
    with TestClient(app) as c:
        with c.stream("POST", "/ask", json={"question": "hedge stream?", "stream": True}) as resp:
            lines = [line for line in resp.iter_lines() if line]
        assert lines == ['data: {"text": "fast-2"}', "data: [DONE]"]

    # Context exit awaits background tasks
    with TestClient(app) as c:
        assert c.get("/stats").json()["total_cost_usd"] == pytest.approx(4.0)

    logs = read_logs(log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(4.0)


def test_never_cache_cutoff_answer_max_tokens(tmp_path):
    call_count = 0

    def handler(model, q, stream):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return FakeCallConfig(
                response=make_response(
                    "partial...",
                    in_tokens=1_000_000,
                    out_tokens=0,
                    finish_reason=types.FinishReason.MAX_TOKENS,
                )
            )
        return FakeCallConfig(
            response=make_response(
                "complete answer",
                in_tokens=1_000_000,
                out_tokens=0,
                finish_reason=types.FinishReason.STOP,
            )
        )

    svc, client, log_file = make_service(tmp_path, handler)
    app = create_app(svc)
    with TestClient(app) as c:
        r1 = c.post("/ask", json={"question": "long"})
        assert r1.json() == {"answer": "partial..."}

        r2 = c.post("/ask", json={"question": "long"})
        assert r2.json() == {"answer": "complete answer"}

        r3 = c.post("/ask", json={"question": "long"})
        assert r3.json() == {"answer": "complete answer"}
        assert call_count == 2
        assert c.get("/stats").json()["total_cost_usd"] == pytest.approx(2.0)


def test_never_cache_cutoff_stream(tmp_path):
    call_count = 0

    def handler(model, q, stream):
        nonlocal call_count
        call_count += 1
        if stream:
            return FakeCallConfig(
                stream_chunks=[
                    (0.0, make_response("cut ", in_tokens=0, out_tokens=0, finish_reason=types.FinishReason.MAX_TOKENS)),
                ]
            )
        return FakeCallConfig(
            response=make_response("full", in_tokens=0, out_tokens=0, finish_reason=types.FinishReason.STOP),
        )

    svc, _, _ = make_service(tmp_path, handler)
    app = create_app(svc)
    with TestClient(app) as c:
        with c.stream("POST", "/ask", json={"question": "long-s", "stream": True}) as r1:
            assert [l for l in r1.iter_lines() if l] == ['data: {"text": "cut "}', "data: [DONE]"]
        r2 = c.post("/ask", json={"question": "long-s"})
        assert r2.json() == {"answer": "full"}
        assert call_count == 2


def test_two_concurrent_requests_on_expired_cache_both_get_answer(tmp_path):
    call_count = 0

    def handler(model, q, stream):
        nonlocal call_count
        call_count += 1
        return FakeCallConfig(
            delay=0.05,
            response=make_response(f"ans-{call_count}", in_tokens=1_000_000, out_tokens=0),
        )

    svc, _, _ = make_service(tmp_path, handler, cache_seconds=0.05)
    app = create_app(svc)

    async def run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            r0 = await ac.post("/ask", json={"question": "race"})
            assert r0.status_code == 200
            await asyncio.sleep(0.08)  # let cache expire
            r1, r2 = await asyncio.gather(
                ac.post("/ask", json={"question": "race"}),
                ac.post("/ask", json={"question": "race"}),
            )
            assert r1.status_code == 200
            assert r2.status_code == 200
            assert r1.json()["answer"].startswith("ans-")
            assert r2.json()["answer"].startswith("ans-")

    asyncio.run(run())


def test_caller_disconnects_before_first_words_logs_and_counts_cost(tmp_path):
    def handler(model, q, stream):
        return FakeCallConfig(
            delay=0.15,
            stream_chunks=[
                (0.0, make_response("delayed", in_tokens=1_000_000, out_tokens=500_000)),
            ],
        )

    svc, _, log_file = make_service(tmp_path, handler, hedge_delay=1.0)
    app = create_app(svc)

    async def run():
        # Simulate ASGI client disconnecting before first words arrive
        async def simulate_disconnect():
            gen = svc.stream_answer("disconnect me")
            task = asyncio.create_task(gen.__anext__())
            await asyncio.sleep(0.03)
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            await gen.aclose()

        await simulate_disconnect()
        if svc.background_tasks:
            await asyncio.gather(*list(svc.background_tasks), return_exceptions=True)

    asyncio.run(run())

    # 1M * 1.0 + 0.5M * 2.0 = 2.0
    assert svc.total_cost_usd == pytest.approx(2.0)
    logs = read_logs(log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(2.0)
    assert logs[0]["status"] == "disconnected"


def test_one_model_answers_other_blocks_prompt_cost_still_in_total(tmp_path):
    def handler(model, q, stream):
        if model == "model-1":
            return FakeCallConfig(
                delay=0.01,
                response=make_response(
                    None,
                    in_tokens=1_000_000,
                    out_tokens=0,
                    finish_reason=types.FinishReason.SAFETY,
                    block_reason=types.BlockedReason.SAFETY,
                    empty_candidates=True,
                ),
            )
        return FakeCallConfig(
            delay=0.01,
            response=make_response("safe answer", in_tokens=1_000_000, out_tokens=500_000),
        )

    svc, _, log_file = make_service(tmp_path, handler)
    app = create_app(svc)
    with TestClient(app) as c:
        r = c.post("/ask", json={"question": "edge"})
        assert r.status_code == 200
        assert r.json() == {"answer": "safe answer"}
        # model-1 blocked (1M * 1.0 = 1.0), model-2 answered (1M * 3.0 + 0.5M * 6.0 = 6.0) -> 7.0
        assert c.get("/stats").json()["total_cost_usd"] == pytest.approx(7.0)

    logs = read_logs(log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == pytest.approx(7.0)


def test_env_configuration(tmp_path, monkeypatch):
    log_path = str(tmp_path / "env.jsonl")
    monkeypatch.setenv("FIRST_MODEL", "m-a")
    monkeypatch.setenv("SECOND_MODEL", "m-b")
    monkeypatch.setenv("FIRST_PRICE_IN", "2")
    monkeypatch.setenv("FIRST_PRICE_OUT", "4")
    monkeypatch.setenv("SECOND_PRICE_IN", "5")
    monkeypatch.setenv("SECOND_PRICE_OUT", "10")
    monkeypatch.setenv("CACHE_SECONDS", "120")
    monkeypatch.setenv("LOG_FILE", log_path)

    svc = AnswerService(client=FakeClient(lambda m, q, s: FakeCallConfig(response=make_response("ok"))))
    assert svc.first_model == "m-a"
    assert svc.second_model == "m-b"
    assert svc.first_price_in == 2.0
    assert svc.first_price_out == 4.0
    assert svc.second_price_in == 5.0
    assert svc.second_price_out == 10.0
    assert svc.cache_seconds == 120.0
    assert svc.log_file == log_path
