import asyncio
import json
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from google.genai import types

from app import ModelConfig, Settings, create_app


def make_response(
    text: str | None,
    finish_reason: str = "STOP",
    prompt_tokens: int = 100,
    output_tokens: int = 50,
) -> types.GenerateContentResponse:
    parts = [types.Part(text=text)] if text is not None else None
    content = types.Content(parts=parts) if parts is not None else None
    candidate = types.Candidate(
        content=content,
        finish_reason=finish_reason,
    )
    return types.GenerateContentResponse(
        candidates=[candidate],
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=prompt_tokens,
            candidates_token_count=output_tokens,
        ),
    )


def make_chunk(
    text: str | None,
    finish_reason: str | None = None,
    prompt_tokens: int | None = None,
    output_tokens: int | None = None,
) -> types.GenerateContentResponse:
    parts = [types.Part(text=text)] if text is not None else None
    content = types.Content(parts=parts) if parts is not None else None
    candidate = types.Candidate(
        content=content,
        finish_reason=finish_reason,
    )
    usage = None
    if prompt_tokens is not None or output_tokens is not None:
        usage = types.GenerateContentResponseUsageMetadata(
            prompt_token_count=prompt_tokens,
            candidates_token_count=output_tokens,
        )
    return types.GenerateContentResponse(
        candidates=[candidate],
        usage_metadata=usage,
    )


class FakeAioModels:
    def __init__(self, gc_handler=None, gcs_handler=None):
        self._gc_handler = gc_handler
        self._gcs_handler = gcs_handler
        self.calls: list[tuple[str, str, str]] = []

    async def generate_content(self, *, model: str, contents: str, config: Any = None):
        self.calls.append(("generate_content", model, contents))
        return await self._gc_handler(model, contents)

    async def generate_content_stream(
        self, *, model: str, contents: str, config: Any = None
    ):
        self.calls.append(("generate_content_stream", model, contents))
        return self._gcs_handler(model, contents)


class FakeClient:
    def __init__(self, gc_handler=None, gcs_handler=None):
        self.models = FakeAioModels(gc_handler, gcs_handler)
        self.aio = type("Aio", (), {"models": self.models})()


def make_settings(tmp_path: Path, **overrides) -> Settings:
    log_file = str(tmp_path / "requests.jsonl")
    defaults = dict(
        first_model=ModelConfig(name="model-1", price_in=1.0, price_out=2.0),
        second_model=ModelConfig(name="model-2", price_in=3.0, price_out=6.0),
        cache_seconds=3600.0,
        log_file=log_file,
        hedge_delay=0.05,
    )
    defaults.update(overrides)
    return Settings(**defaults)


def read_log_lines(log_file: str) -> list[dict[str, Any]]:
    p = Path(log_file)
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line]


def test_default_settings_from_env(monkeypatch, tmp_path):
    monkeypatch.delenv("CACHE_SECONDS", raising=False)
    monkeypatch.setenv("FIRST_MODEL", "m1")
    monkeypatch.setenv("SECOND_MODEL", "m2")
    monkeypatch.setenv("FIRST_PRICE_IN", "0.5")
    monkeypatch.setenv("FIRST_PRICE_OUT", "1.5")
    monkeypatch.setenv("SECOND_PRICE_IN", "2.0")
    monkeypatch.setenv("SECOND_PRICE_OUT", "4.0")
    monkeypatch.setenv("LOG_FILE", str(tmp_path / "env.jsonl"))

    s = Settings.from_env()
    assert s.cache_seconds == 3600.0
    assert s.hedge_delay == 2.0
    assert s.first_model == ModelConfig("m1", 0.5, 1.5)
    assert s.second_model == ModelConfig("m2", 2.0, 4.0)


def test_basic_ask_and_cache_and_stats(tmp_path):
    settings = make_settings(tmp_path)

    async def gc(model, contents):
        return make_response("42", "STOP", prompt_tokens=1_000_000, output_tokens=500_000)

    client_mock = FakeClient(gc_handler=gc)
    app = create_app(settings=settings, client=client_mock)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "What is 6*7?"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "42"}

        # 1M * $1 + 0.5M * $2 = $2.0
        stats1 = client.get("/stats")
        assert stats1.status_code == 200
        assert stats1.json()["total_cost_usd"] == pytest.approx(2.0)

        # Second request hits cache: no model call, 0 cost
        r2 = client.post("/ask", json={"question": "What is 6*7?"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "42"}
        assert len(client_mock.models.calls) == 1
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(2.0)

    lines = read_log_lines(settings.log_file)
    assert len(lines) == 2
    assert lines[0]["cost_usd"] == pytest.approx(2.0)
    assert lines[1]["cost_usd"] == pytest.approx(0.0)


def test_streaming_sse_and_cache(tmp_path):
    settings = make_settings(tmp_path)

    async def gcs(model, contents):
        yield make_chunk("Hello ")
        yield make_chunk("world!", finish_reason="STOP", prompt_tokens=500_000, output_tokens=250_000)

    client_mock = FakeClient(gcs_handler=gcs)
    app = create_app(settings=settings, client=client_mock)

    with TestClient(app) as client:
        with client.stream("POST", "/ask", json={"question": "hi", "stream": True}) as resp:
            assert resp.status_code == 200
            raw_lines = [line for line in resp.iter_lines() if line]

        assert raw_lines == [
            'data: {"text": "Hello "}',
            'data: {"text": "world!"}',
            "data: [DONE]",
        ]
        # 0.5M * $1 + 0.25M * $2 = $1.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(1.0)

        # Cached stream
        with client.stream("POST", "/ask", json={"question": "hi", "stream": True}) as resp2:
            raw_lines2 = [line for line in resp2.iter_lines() if line]
        assert raw_lines2 == ['data: {"text": "Hello world!"}', "data: [DONE]"]
        assert len(client_mock.models.calls) == 1


def test_never_cache_cutoff_answer_non_streaming(tmp_path):
    settings = make_settings(tmp_path)
    calls = 0

    async def gc(model, contents):
        nonlocal calls
        calls += 1
        if calls == 1:
            return make_response("partial", finish_reason="MAX_TOKENS", prompt_tokens=100_000, output_tokens=100_000)
        return make_response("complete", finish_reason="STOP", prompt_tokens=100_000, output_tokens=100_000)

    app = create_app(settings=settings, client=FakeClient(gc_handler=gc))

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "essay"})
        assert r1.json() == {"answer": "partial"}

        r2 = client.post("/ask", json={"question": "essay"})
        assert r2.json() == {"answer": "complete"}

        r3 = client.post("/ask", json={"question": "essay"})
        assert r3.json() == {"answer": "complete"}
        assert calls == 2


def test_never_cache_cutoff_answer_streaming(tmp_path):
    settings = make_settings(tmp_path)
    calls = 0

    async def gcs(model, contents):
        nonlocal calls
        calls += 1
        if calls == 1:
            yield make_chunk("cut", finish_reason="MAX_TOKENS", prompt_tokens=100_000, output_tokens=50_000)
        else:
            yield make_chunk("full", finish_reason="STOP", prompt_tokens=100_000, output_tokens=50_000)

    app = create_app(settings=settings, client=FakeClient(gcs_handler=gcs))

    with TestClient(app) as client:
        with client.stream("POST", "/ask", json={"question": "q", "stream": True}) as r1:
            assert [l for l in r1.iter_lines() if l] == ['data: {"text": "cut"}', "data: [DONE]"]

        with client.stream("POST", "/ask", json={"question": "q", "stream": True}) as r2:
            assert [l for l in r2.iter_lines() if l] == ['data: {"text": "full"}', "data: [DONE]"]
        assert calls == 2


def test_second_model_answers_when_first_down_and_is_cached(tmp_path):
    settings = make_settings(tmp_path)

    async def gc(model, contents):
        if model == "model-1":
            raise RuntimeError("model-1 is down")
        return make_response("from-model-2", "STOP", prompt_tokens=1_000_000, output_tokens=0)

    client_mock = FakeClient(gc_handler=gc)
    app = create_app(settings=settings, client=client_mock)

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "q1"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "from-model-2"}
        # model-2 price_in = 3.0 -> $3.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(3.0)

        # Model-1 is still down, but second request uses cache without paying
        r2 = client.post("/ask", json={"question": "q1"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "from-model-2"}
        assert len(client_mock.models.calls) == 2  # only the initial m1 + m2 calls
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(3.0)


def test_slow_first_model_hedges_to_second_and_both_costs_recorded(tmp_path):
    settings = make_settings(tmp_path, hedge_delay=0.05)

    async def gc(model, contents):
        if model == "model-1":
            await asyncio.sleep(0.25)
            return make_response("slow-1", "STOP", prompt_tokens=1_000_000, output_tokens=0)
        await asyncio.sleep(0.02)
        return make_response("fast-2", "STOP", prompt_tokens=1_000_000, output_tokens=0)

    app = create_app(settings=settings, client=FakeClient(gc_handler=gc))

    with TestClient(app) as client:
        t0 = time.monotonic()
        r1 = client.post("/ask", json={"question": "slow-q"})
        elapsed = time.monotonic() - t0
        assert r1.status_code == 200
        assert r1.json() == {"answer": "fast-2"}
        assert elapsed < 0.2  # returned before model-1 finished

    # After TestClient exits (lifespan shutdown awaited background tasks), both costs are recorded
    lines = read_log_lines(settings.log_file)
    assert len(lines) == 1
    # model-1: $1.0, model-2: $3.0 -> total $4.0
    assert lines[0]["cost_usd"] == pytest.approx(4.0)
    assert app.state.service.total_cost_usd == pytest.approx(4.0)


def test_streaming_slow_first_model_hedges_and_records_both_costs(tmp_path):
    settings = make_settings(tmp_path, hedge_delay=0.05)

    async def gcs(model, contents):
        if model == "model-1":
            await asyncio.sleep(0.25)
            yield make_chunk("late-1", finish_reason="STOP", prompt_tokens=1_000_000, output_tokens=0)
        else:
            await asyncio.sleep(0.02)
            yield make_chunk("fast-2", finish_reason="STOP", prompt_tokens=1_000_000, output_tokens=0)

    app = create_app(settings=settings, client=FakeClient(gcs_handler=gcs))

    with TestClient(app) as client:
        with client.stream("POST", "/ask", json={"question": "sq", "stream": True}) as resp:
            assert [l for l in resp.iter_lines() if l] == [
                'data: {"text": "fast-2"}',
                "data: [DONE]",
            ]

    lines = read_log_lines(settings.log_file)
    assert len(lines) == 1
    assert lines[0]["cost_usd"] == pytest.approx(4.0)
    assert app.state.service.total_cost_usd == pytest.approx(4.0)


def test_two_concurrent_requests_on_expired_cache(tmp_path):
    settings = make_settings(tmp_path, cache_seconds=0.05)
    call_count = 0

    async def gc(model, contents):
        nonlocal call_count
        call_count += 1
        await asyncio.sleep(0.02)
        return make_response(f"ans-{call_count}", "STOP", prompt_tokens=100, output_tokens=50)

    app = create_app(settings=settings, client=FakeClient(gc_handler=gc))

    async def run_test():
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
                r0 = await ac.post("/ask", json={"question": "exp"})
                assert r0.status_code == 200
                await asyncio.sleep(0.07)  # expire cache

                r1, r2 = await asyncio.gather(
                    ac.post("/ask", json={"question": "exp"}),
                    ac.post("/ask", json={"question": "exp"}),
                )
                assert r1.status_code == 200
                assert r2.status_code == 200
                assert "answer" in r1.json()
                assert "answer" in r2.json()

    asyncio.run(run_test())


def test_caller_disconnects_before_first_words_still_logs_and_counts_cost(tmp_path):
    settings = make_settings(tmp_path, hedge_delay=1.0)

    async def gc(model, contents):
        await asyncio.sleep(0.15)
        return make_response("delayed", "STOP", prompt_tokens=1_000_000, output_tokens=0)

    app = create_app(settings=settings, client=FakeClient(gc_handler=gc))

    async def run_test():
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
                with pytest.raises(asyncio.TimeoutError):
                    await asyncio.wait_for(
                        ac.post("/ask", json={"question": "dc"}),
                        timeout=0.05,
                    )

    asyncio.run(run_test())

    lines = read_log_lines(settings.log_file)
    assert len(lines) == 1
    assert lines[0]["cost_usd"] == pytest.approx(1.0)
    assert app.state.service.total_cost_usd == pytest.approx(1.0)


def test_one_answers_other_blocks_prompt_both_costs_in_total(tmp_path):
    settings = make_settings(tmp_path, hedge_delay=0.05)

    async def gc(model, contents):
        if model == "model-1":
            # Blocked by safety, still charged prompt tokens
            return make_response(None, finish_reason="SAFETY", prompt_tokens=1_000_000, output_tokens=0)
        return make_response("safe-answer", finish_reason="STOP", prompt_tokens=1_000_000, output_tokens=500_000)

    app = create_app(settings=settings, client=FakeClient(gc_handler=gc))

    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "tricky"})
        assert r.status_code == 200
        assert r.json() == {"answer": "safe-answer"}
        # model-1: 1M * $1 = $1.0
        # model-2: 1M * $3 + 0.5M * $6 = $6.0
        # total = $7.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(7.0)

    lines = read_log_lines(settings.log_file)
    assert len(lines) == 1
    assert lines[0]["cost_usd"] == pytest.approx(7.0)


def test_both_models_fail_returns_502_and_logs(tmp_path):
    settings = make_settings(tmp_path, hedge_delay=0.05)

    async def gc(model, contents):
        raise RuntimeError(f"{model} failed")

    app = create_app(settings=settings, client=FakeClient(gc_handler=gc))

    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "fail"})
        assert r.status_code == 502

    lines = read_log_lines(settings.log_file)
    assert len(lines) == 1
    assert lines[0]["cost_usd"] == 0.0
    assert lines[0]["status"] == "error"
