import asyncio
import json
import time
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app import create_app


def make_usage(prompt_tokens=100, output_tokens=50):
    return SimpleNamespace(
        prompt_token_count=prompt_tokens,
        candidates_token_count=output_tokens,
        thoughts_token_count=0,
    )


def make_response(
    text="hello",
    finish_reason="STOP",
    prompt_tokens=100,
    output_tokens=50,
    block_reason=None,
):
    candidate = SimpleNamespace(
        finish_reason=finish_reason,
        content=SimpleNamespace(parts=[SimpleNamespace(text=text)] if text is not None else []),
    )
    feedback = (
        SimpleNamespace(block_reason=block_reason) if block_reason is not None else None
    )
    return SimpleNamespace(
        text=text,
        candidates=[candidate] if block_reason is None else [],
        prompt_feedback=feedback,
        usage_metadata=make_usage(prompt_tokens, output_tokens),
    )


def make_chunk(
    text="",
    finish_reason=None,
    prompt_tokens=None,
    output_tokens=None,
    block_reason=None,
):
    usage = (
        make_usage(prompt_tokens or 0, output_tokens or 0)
        if (prompt_tokens is not None or output_tokens is not None)
        else None
    )
    candidate = SimpleNamespace(
        finish_reason=finish_reason,
        content=SimpleNamespace(parts=[SimpleNamespace(text=text)] if text else []),
    )
    feedback = (
        SimpleNamespace(block_reason=block_reason) if block_reason is not None else None
    )
    return SimpleNamespace(
        text=text,
        candidates=[candidate] if block_reason is None else [],
        prompt_feedback=feedback,
        usage_metadata=usage,
    )


class FakeAsyncModels:
    def __init__(self, gen_fn=None, stream_fn=None):
        self._gen_fn = gen_fn
        self._stream_fn = stream_fn
        self.calls = []

    async def generate_content(self, *, model, contents, config=None):
        self.calls.append(("generate_content", model, contents))
        return await self._gen_fn(model, contents)

    async def generate_content_stream(self, *, model, contents, config=None):
        self.calls.append(("generate_content_stream", model, contents))
        return self._stream_fn(model, contents)


class FakeClient:
    def __init__(self, gen_fn=None, stream_fn=None):
        self.models = FakeAsyncModels(gen_fn=gen_fn, stream_fn=stream_fn)
        self.aio = SimpleNamespace(models=self.models)


def read_log_lines(log_path):
    return [
        json.loads(line)
        for line in log_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def test_basic_ask_stats_and_log(tmp_path):
    log_file = tmp_path / "req.jsonl"

    async def gen_fn(model, contents):
        return make_response(
            text="42", finish_reason="STOP", prompt_tokens=1_000_000, output_tokens=500_000
        )

    fake_client = FakeClient(gen_fn=gen_fn)
    app = create_app(
        client=fake_client,
        first_model="m1",
        second_model="m2",
        first_price_in=1.0,
        first_price_out=2.0,
        second_price_in=3.0,
        second_price_out=4.0,
        cache_seconds=3600,
        log_file=str(log_file),
    )

    with TestClient(app) as client:
        resp = client.post("/ask", json={"question": "meaning?"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "42"}

        stats = client.get("/stats")
        assert stats.status_code == 200
        # 1M * 1.0 + 0.5M * 2.0 = 2.0
        assert stats.json()["total_cost_usd"] == pytest.approx(2.0)

        # Cached second call
        resp2 = client.post("/ask", json={"question": "meaning?"})
        assert resp2.status_code == 200
        assert resp2.json() == {"answer": "42"}
        assert len(fake_client.models.calls) == 1
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(2.0)

    lines = read_log_lines(log_file)
    assert len(lines) == 2
    assert lines[0]["cost_usd"] == pytest.approx(2.0)
    assert lines[1]["cost_usd"] == pytest.approx(0.0)


def test_streaming_sse(tmp_path):
    log_file = tmp_path / "req.jsonl"

    def stream_fn(model, contents):
        async def _gen():
            yield make_chunk(text="Hello ")
            yield make_chunk(
                text="world", finish_reason="STOP", prompt_tokens=500_000, output_tokens=250_000
            )

        return _gen()

    fake_client = FakeClient(stream_fn=stream_fn)
    app = create_app(
        client=fake_client,
        first_model="m1",
        second_model="m2",
        first_price_in=2.0,
        first_price_out=4.0,
        log_file=str(log_file),
    )

    with TestClient(app) as client:
        with client.stream(
            "POST", "/ask", json={"question": "greet", "stream": True}
        ) as resp:
            assert resp.status_code == 200
            body = "".join(resp.iter_text())

        events = [line for line in body.splitlines() if line.startswith("data: ")]
        assert events == [
            'data: {"text": "Hello "}',
            'data: {"text": "world"}',
            "data: [DONE]",
        ]
        # 0.5M * 2.0 + 0.25M * 4.0 = 2.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(2.0)

        # Streaming cache hit
        with client.stream(
            "POST", "/ask", json={"question": "greet", "stream": True}
        ) as resp2:
            body2 = "".join(resp2.iter_text())
        events2 = [line for line in body2.splitlines() if line.startswith("data: ")]
        assert events2 == ['data: {"text": "Hello world"}', "data: [DONE]"]
        assert len(fake_client.models.calls) == 1

    lines = read_log_lines(log_file)
    assert len(lines) == 2
    assert lines[0]["cost_usd"] == pytest.approx(2.0)
    assert lines[1]["cost_usd"] == pytest.approx(0.0)


def test_never_cache_cutoff_answer(tmp_path):
    log_file = tmp_path / "req.jsonl"
    call_num = 0

    async def gen_fn(model, contents):
        nonlocal call_num
        call_num += 1
        if call_num == 1:
            return make_response(text="partial...", finish_reason="MAX_TOKENS")
        return make_response(text="complete!", finish_reason="STOP")

    fake_client = FakeClient(gen_fn=gen_fn)
    app = create_app(
        client=fake_client,
        first_model="m1",
        second_model="m2",
        first_price_in=1.0,
        first_price_out=1.0,
        log_file=str(log_file),
    )

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "q"})
        assert r1.json() == {"answer": "partial..."}

        r2 = client.post("/ask", json={"question": "q"})
        assert r2.json() == {"answer": "complete!"}
        assert call_num == 2

        # Third call should hit cache now that complete! had STOP
        r3 = client.post("/ask", json={"question": "q"})
        assert r3.json() == {"answer": "complete!"}
        assert call_num == 2


def test_second_model_answer_is_cached_while_first_is_down(tmp_path):
    log_file = tmp_path / "req.jsonl"

    async def gen_fn(model, contents):
        if model == "m1":
            raise RuntimeError("m1 is down")
        return make_response(text="from m2", finish_reason="STOP")

    fake_client = FakeClient(gen_fn=gen_fn)
    app = create_app(
        client=fake_client,
        first_model="m1",
        second_model="m2",
        second_price_in=1.0,
        second_price_out=1.0,
        log_file=str(log_file),
    )

    with TestClient(app) as client:
        r1 = client.post("/ask", json={"question": "q"})
        assert r1.json() == {"answer": "from m2"}
        cost_after_first = client.get("/stats").json()["total_cost_usd"]
        assert cost_after_first > 0

        # Second call hits cache, does not call m1 or m2
        r2 = client.post("/ask", json={"question": "q"})
        assert r2.json() == {"answer": "from m2"}
        assert len(fake_client.models.calls) == 2
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(
            cost_after_first
        )


def test_concurrent_requests_on_just_expired_cache(tmp_path, monkeypatch):
    log_file = tmp_path / "req.jsonl"
    now = [1000.0]
    monkeypatch.setattr(time, "time", lambda: now[0])

    counter = 0

    async def gen_fn(model, contents):
        nonlocal counter
        counter += 1
        await asyncio.sleep(0.05)
        return make_response(text=f"ans-{counter}", finish_reason="STOP")

    fake_client = FakeClient(gen_fn=gen_fn)
    app = create_app(
        client=fake_client,
        first_model="m1",
        second_model="m2",
        cache_seconds=10.0,
        log_file=str(log_file),
    )

    async def run_test():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as ac:
            r1 = await ac.post("/ask", json={"question": "q"})
            assert r1.json()["answer"] == "ans-1"

            # Advance time past expiration
            now[0] += 11.0

            res_a, res_b = await asyncio.gather(
                ac.post("/ask", json={"question": "q"}),
                ac.post("/ask", json={"question": "q"}),
            )
            assert res_a.status_code == 200
            assert res_b.status_code == 200
            assert res_a.json()["answer"].startswith("ans-")
            assert res_b.json()["answer"].startswith("ans-")

    asyncio.run(run_test())


def test_slow_first_model_hedges_and_logs_both_costs(tmp_path):
    log_file = tmp_path / "req.jsonl"

    async def gen_fn(model, contents):
        if model == "m1":
            await asyncio.sleep(0.25)
            return make_response(
                text="slow m1",
                finish_reason="STOP",
                prompt_tokens=1_000_000,
                output_tokens=0,
            )
        await asyncio.sleep(0.02)
        return make_response(
            text="fast m2",
            finish_reason="STOP",
            prompt_tokens=1_000_000,
            output_tokens=0,
        )

    fake_client = FakeClient(gen_fn=gen_fn)
    app = create_app(
        client=fake_client,
        first_model="m1",
        second_model="m2",
        first_price_in=1.5,
        first_price_out=0.0,
        second_price_in=2.5,
        second_price_out=0.0,
        hedge_seconds=0.05,
        log_file=str(log_file),
    )

    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "slow?"})
        assert r.status_code == 200
        assert r.json() == {"answer": "fast m2"}

        # Wait for slow m1 to finish in background
        time.sleep(0.3)
        stats = client.get("/stats").json()
        # Both m1 (1.5) and m2 (2.5) = 4.0
        assert stats["total_cost_usd"] == pytest.approx(4.0)

    lines = read_log_lines(log_file)
    assert len(lines) == 1
    assert lines[0]["cost_usd"] == pytest.approx(4.0)


def test_caller_leaves_before_first_words_still_logs_and_costs(tmp_path):
    log_file = tmp_path / "req.jsonl"

    def stream_fn(model, contents):
        async def _gen():
            await asyncio.sleep(0.15)
            yield make_chunk(
                text="late words",
                finish_reason="STOP",
                prompt_tokens=1_000_000,
                output_tokens=500_000,
            )

        return _gen()

    fake_client = FakeClient(stream_fn=stream_fn)
    app = create_app(
        client=fake_client,
        first_model="m1",
        second_model="m2",
        first_price_in=1.0,
        first_price_out=2.0,
        log_file=str(log_file),
    )

    async def run_test():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as ac:
            # Start streaming request and disconnect before first words arrive
            try:
                async with ac.stream(
                    "POST",
                    "/ask",
                    json={"question": "disconnect", "stream": True},
                    timeout=0.05,
                ) as resp:
                    async for _ in resp.aiter_text():
                        pass
            except httpx.ReadTimeout:
                pass

            # Wait for background model stream to finish
            await asyncio.sleep(0.25)
            stats = await ac.get("/stats")
            assert stats.json()["total_cost_usd"] == pytest.approx(2.0)

    asyncio.run(run_test())
    lines = read_log_lines(log_file)
    assert len(lines) == 1
    assert lines[0]["cost_usd"] == pytest.approx(2.0)


def test_one_model_answers_other_blocks_prompt_total_includes_paid_answer(tmp_path):
    log_file = tmp_path / "req.jsonl"

    async def gen_fn(model, contents):
        if model == "m1":
            return make_response(
                text=None,
                prompt_tokens=1_000_000,
                output_tokens=0,
                block_reason="SAFETY",
            )
        return make_response(
            text="safe answer",
            finish_reason="STOP",
            prompt_tokens=1_000_000,
            output_tokens=500_000,
        )

    fake_client = FakeClient(gen_fn=gen_fn)
    app = create_app(
        client=fake_client,
        first_model="m1",
        second_model="m2",
        first_price_in=0.5,
        first_price_out=0.0,
        second_price_in=1.0,
        second_price_out=2.0,
        log_file=str(log_file),
    )

    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "borderline"})
        assert r.status_code == 200
        assert r.json() == {"answer": "safe answer"}
        # m1 prompt block cost (0.5) + m2 answer cost (1.0 + 1.0 = 2.0) = 2.5
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(2.5)

    lines = read_log_lines(log_file)
    assert len(lines) == 1
    assert lines[0]["cost_usd"] == pytest.approx(2.5)


def test_env_configuration(tmp_path, monkeypatch):
    log_file = tmp_path / "env_req.jsonl"
    monkeypatch.setenv("FIRST_MODEL", "env-m1")
    monkeypatch.setenv("SECOND_MODEL", "env-m2")
    monkeypatch.setenv("FIRST_PRICE_IN", "4.0")
    monkeypatch.setenv("FIRST_PRICE_OUT", "6.0")
    monkeypatch.setenv("SECOND_PRICE_IN", "8.0")
    monkeypatch.setenv("SECOND_PRICE_OUT", "10.0")
    monkeypatch.setenv("CACHE_SECONDS", "120")
    monkeypatch.setenv("LOG_FILE", str(log_file))

    async def gen_fn(model, contents):
        assert model == "env-m1"
        return make_response(
            text="env ok", finish_reason="STOP", prompt_tokens=500_000, output_tokens=500_000
        )

    fake_client = FakeClient(gen_fn=gen_fn)
    app = create_app(client=fake_client)

    with TestClient(app) as client:
        r = client.post("/ask", json={"question": "env?"})
        assert r.status_code == 200
        assert r.json() == {"answer": "env ok"}
        # 0.5M * 4.0 + 0.5M * 6.0 = 5.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(5.0)


def test_streaming_cutoff_not_cached_and_slow_hedge(tmp_path):
    log_file = tmp_path / "stream_edge.jsonl"
    call_num = 0

    def stream_fn(model, contents):
        nonlocal call_num
        call_num += 1
        current = call_num

        async def _gen():
            if current == 1:
                yield make_chunk(
                    text="cut",
                    finish_reason="MAX_TOKENS",
                    prompt_tokens=1_000_000,
                    output_tokens=0,
                )
            elif model == "m1":
                await asyncio.sleep(0.25)
                yield make_chunk(
                    text="slow-m1",
                    finish_reason="STOP",
                    prompt_tokens=1_000_000,
                    output_tokens=0,
                )
            else:
                await asyncio.sleep(0.02)
                yield make_chunk(
                    text="fast-m2",
                    finish_reason="STOP",
                    prompt_tokens=1_000_000,
                    output_tokens=0,
                )

        return _gen()

    fake_client = FakeClient(stream_fn=stream_fn)
    app = create_app(
        client=fake_client,
        first_model="m1",
        second_model="m2",
        first_price_in=1.0,
        first_price_out=0.0,
        second_price_in=2.0,
        second_price_out=0.0,
        hedge_seconds=0.05,
        log_file=str(log_file),
    )

    with TestClient(app) as client:
        with client.stream(
            "POST", "/ask", json={"question": "q", "stream": True}
        ) as r1:
            assert 'data: {"text": "cut"}' in "".join(r1.iter_text())

        # Second call is NOT cached because first was MAX_TOKENS; m1 is slow -> m2 wins
        with client.stream(
            "POST", "/ask", json={"question": "q", "stream": True}
        ) as r2:
            assert 'data: {"text": "fast-m2"}' in "".join(r2.iter_text())

        time.sleep(0.3)
        # call 1 (m1=1.0) + call 2 (m1=1.0 + m2=2.0) = 4.0
        assert client.get("/stats").json()["total_cost_usd"] == pytest.approx(4.0)

    lines = read_log_lines(log_file)
    assert len(lines) == 2
    assert lines[0]["cost_usd"] == pytest.approx(1.0)
    assert lines[1]["cost_usd"] == pytest.approx(3.0)

