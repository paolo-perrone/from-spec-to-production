from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, AsyncIterator, Callable

from fastapi.testclient import TestClient
from google import genai
from google.genai import types
import httpx
import pytest

from app import Settings, create_app


def make_response(
    text: str | None,
    prompt_tokens: int = 0,
    output_tokens: int = 0,
    thoughts_tokens: int | None = None,
) -> types.GenerateContentResponse:
    candidates = []
    if text is not None:
        candidates.append(
            types.Candidate(content=types.Content(parts=[types.Part(text=text)]))
        )
    usage = types.GenerateContentResponseUsageMetadata(
        prompt_token_count=prompt_tokens,
        candidates_token_count=output_tokens,
        thoughts_token_count=thoughts_tokens,
    )
    return types.GenerateContentResponse(candidates=candidates, usage_metadata=usage)


class FakeAsyncModels:
    def __init__(
        self,
        generate_fn: Callable[[str, str], Any] | None = None,
        stream_fn: Callable[[str, str], AsyncIterator[Any]] | None = None,
    ) -> None:
        self.generate_fn = generate_fn
        self.stream_fn = stream_fn
        self.calls: list[tuple[str, str, str]] = []

    async def generate_content(self, *, model: str, contents: str) -> Any:
        self.calls.append(("generate_content", model, contents))
        assert self.generate_fn is not None
        res = self.generate_fn(model, contents)
        if asyncio.iscoroutine(res):
            return await res
        return res

    async def generate_content_stream(
        self, *, model: str, contents: str
    ) -> AsyncIterator[Any]:
        self.calls.append(("generate_content_stream", model, contents))
        assert self.stream_fn is not None
        res = self.stream_fn(model, contents)
        if asyncio.iscoroutine(res):
            return await res
        return res


class FakeClient:
    def __init__(
        self,
        generate_fn: Callable[[str, str], Any] | None = None,
        stream_fn: Callable[[str, str], AsyncIterator[Any]] | None = None,
    ) -> None:
        self.models = FakeAsyncModels(generate_fn=generate_fn, stream_fn=stream_fn)
        self.aio = self


def make_settings(tmp_path: Path, **overrides: Any) -> Settings:
    defaults = dict(
        first_model="model-first",
        second_model="model-second",
        first_price_in=1.0,
        first_price_out=2.0,
        second_price_in=0.5,
        second_price_out=1.5,
        cache_seconds=3600.0,
        log_file=str(tmp_path / "requests.jsonl"),
        hedge_delay_seconds=0.05,
    )
    defaults.update(overrides)
    return Settings(**defaults)


def read_log_lines(log_file: str | Path) -> list[dict[str, Any]]:
    path = Path(log_file)
    if not path.exists():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def parse_sse(body: str) -> list[str]:
    events: list[str] = []
    for block in body.strip().split("\n\n"):
        for line in block.splitlines():
            if line.startswith("data: "):
                events.append(line[len("data: ") :])
    return events


def test_ask_basic_cost_and_stats(tmp_path: Path) -> None:
    async def generate(model: str, contents: str) -> types.GenerateContentResponse:
        return make_response(f"answer from {model}: {contents}", 1000, 500)

    fake = FakeClient(generate_fn=generate)
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as tc:
        assert tc.get("/stats").json() == {"total_cost_usd": 0.0}

        resp = tc.post("/ask", json={"question": "What is 2+2?"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "answer from model-first: What is 2+2?"}

        # Cost: (1000 * 1.0 + 500 * 2.0) / 1_000_000 = 0.002
        expected_cost = pytest.approx(0.002)
        assert tc.get("/stats").json()["total_cost_usd"] == expected_cost

    assert fake.models.calls == [("generate_content", "model-first", "What is 2+2?")]
    logs = read_log_lines(settings.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == expected_cost
    assert logs[0]["model"] == "model-first"
    assert logs[0]["cached"] is False


def test_ask_streaming_sse_and_cost(tmp_path: Path) -> None:
    async def stream_gen(model: str, contents: str) -> AsyncIterator[Any]:
        async def _iter() -> AsyncIterator[Any]:
            yield make_response("Hello ", 0, 0)
            await asyncio.sleep(0.01)
            yield make_response("world", 0, 0)
            await asyncio.sleep(0.01)
            # Final metadata-only chunk, as Gemini often sends
            yield make_response(None, 2000, 1000)

        return _iter()

    fake = FakeClient(stream_fn=stream_gen)
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as tc:
        with tc.stream("POST", "/ask", json={"question": "Say hi", "stream": True}) as r:
            assert r.status_code == 200
            assert r.headers["content-type"].startswith("text/event-stream")
            body = "".join(r.iter_text())

        events = parse_sse(body)
        assert events == ['{"text": "Hello "}', '{"text": "world"}', "[DONE]"]

        # Cost: (2000 * 1.0 + 1000 * 2.0) / 1_000_000 = 0.004
        expected_cost = pytest.approx(0.004)
        assert tc.get("/stats").json()["total_cost_usd"] == expected_cost

    logs = read_log_lines(settings.log_file)
    assert len(logs) == 1
    assert logs[0]["cost_usd"] == expected_cost
    assert logs[0]["stream"] is True


def test_fallback_immediately_when_first_model_fails(tmp_path: Path) -> None:
    async def generate(model: str, contents: str) -> types.GenerateContentResponse:
        if model == "model-first":
            raise RuntimeError("first model down")
        return make_response("saved by second", 1000, 2000)

    fake = FakeClient(generate_fn=generate)
    # Large hedge delay proves fallback happens immediately on error without waiting
    settings = make_settings(tmp_path, hedge_delay_seconds=5.0)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as tc:
        resp = tc.post("/ask", json={"question": "help"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "saved by second"}

        # Cost uses SECOND prices: (1000 * 0.5 + 2000 * 1.5) / 1_000_000 = 0.0035
        expected_cost = pytest.approx(0.0035)
        assert tc.get("/stats").json()["total_cost_usd"] == expected_cost

    assert [c[1] for c in fake.models.calls] == ["model-first", "model-second"]
    logs = read_log_lines(settings.log_file)
    assert len(logs) == 1
    assert logs[0]["model"] == "model-second"
    assert logs[0]["cost_usd"] == expected_cost


def test_hedge_second_wins_when_first_is_slow(tmp_path: Path) -> None:
    async def generate(model: str, contents: str) -> types.GenerateContentResponse:
        if model == "model-first":
            await asyncio.sleep(1.0)
            return make_response("slow first", 100, 100)
        await asyncio.sleep(0.01)
        return make_response("fast second", 1000, 1000)

    fake = FakeClient(generate_fn=generate)
    settings = make_settings(tmp_path, hedge_delay_seconds=0.05)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as tc:
        resp = tc.post("/ask", json={"question": "race1"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "fast second"}

        # Second prices: (1000 * 0.5 + 1000 * 1.5) / 1_000_000 = 0.002
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(0.002)

    assert [c[1] for c in fake.models.calls] == ["model-first", "model-second"]


def test_hedge_first_keeps_running_and_wins_over_slower_second(tmp_path: Path) -> None:
    async def generate(model: str, contents: str) -> types.GenerateContentResponse:
        if model == "model-first":
            # Slower than 0.05s hedge delay, but faster than second model
            await asyncio.sleep(0.09)
            return make_response("first still won", 1000, 1000)
        await asyncio.sleep(1.0)
        return make_response("too slow second", 1000, 1000)

    fake = FakeClient(generate_fn=generate)
    settings = make_settings(tmp_path, hedge_delay_seconds=0.05)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as tc:
        resp = tc.post("/ask", json={"question": "race2"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "first still won"}

        # First prices: (1000 * 1.0 + 1000 * 2.0) / 1_000_000 = 0.003
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(0.003)

    assert [c[1] for c in fake.models.calls] == ["model-first", "model-second"]


def test_hedge_first_wins_when_second_fails(tmp_path: Path) -> None:
    async def generate(model: str, contents: str) -> types.GenerateContentResponse:
        if model == "model-first":
            await asyncio.sleep(0.1)
            return make_response("first survived", 500, 500)
        raise RuntimeError("second exploded")

    fake = FakeClient(generate_fn=generate)
    settings = make_settings(tmp_path, hedge_delay_seconds=0.05)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as tc:
        resp = tc.post("/ask", json={"question": "race3"})
        assert resp.status_code == 200
        assert resp.json() == {"answer": "first survived"}


def test_hedge_streaming_second_wins(tmp_path: Path) -> None:
    async def stream_gen(model: str, contents: str) -> AsyncIterator[Any]:
        async def _iter() -> AsyncIterator[Any]:
            if model == "model-first":
                await asyncio.sleep(1.0)
                yield make_response("slow", 100, 100)
            else:
                yield make_response("quick ", 0, 0)
                yield make_response("stream", 1000, 1000)

        return _iter()

    fake = FakeClient(stream_fn=stream_gen)
    settings = make_settings(tmp_path, hedge_delay_seconds=0.05)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as tc:
        resp = tc.post("/ask", json={"question": "stream race", "stream": True})
        assert resp.status_code == 200
        events = parse_sse(resp.text)
        assert events == ['{"text": "quick "}', '{"text": "stream"}', "[DONE]"]
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(0.002)

    assert [c[1] for c in fake.models.calls] == ["model-first", "model-second"]


def test_hedge_streaming_first_keeps_running_and_wins(tmp_path: Path) -> None:
    async def stream_gen(model: str, contents: str) -> AsyncIterator[Any]:
        async def _iter() -> AsyncIterator[Any]:
            if model == "model-first":
                await asyncio.sleep(0.09)
                yield make_response("first ", 0, 0)
                yield make_response("stream won", 1000, 1000)
            else:
                await asyncio.sleep(1.0)
                yield make_response("slow second", 100, 100)

        return _iter()

    fake = FakeClient(stream_fn=stream_gen)
    settings = make_settings(tmp_path, hedge_delay_seconds=0.05)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as tc:
        resp = tc.post("/ask", json={"question": "stream race 2", "stream": True})
        assert resp.status_code == 200
        events = parse_sse(resp.text)
        assert events == ['{"text": "first "}', '{"text": "stream won"}', "[DONE]"]
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(0.003)


def test_both_models_fail_returns_502_and_does_not_cache(tmp_path: Path) -> None:
    attempts = 0

    async def generate(model: str, contents: str) -> types.GenerateContentResponse:
        nonlocal attempts
        attempts += 1
        if attempts <= 2:
            raise RuntimeError(f"{model} failed")
        return make_response("recovered", 1000, 0)

    fake = FakeClient(generate_fn=generate)
    settings = make_settings(tmp_path, hedge_delay_seconds=0.05)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as tc:
        r1 = tc.post("/ask", json={"question": "flaky"})
        assert r1.status_code == 502

        r2 = tc.post("/ask", json={"question": "flaky"})
        assert r2.status_code == 200
        assert r2.json() == {"answer": "recovered"}

    logs = read_log_lines(settings.log_file)
    assert len(logs) == 2
    assert logs[0]["cost_usd"] == 0.0
    assert "error" in logs[0]
    assert logs[1]["cost_usd"] == pytest.approx(0.001)


def test_cache_hits_across_non_streaming_and_streaming_and_expiration(
    tmp_path: Path,
) -> None:
    now = 1000.0

    def fake_clock() -> float:
        return now

    call_count = 0

    async def generate(model: str, contents: str) -> types.GenerateContentResponse:
        nonlocal call_count
        call_count += 1
        return make_response(f"answer #{call_count}", 1000, 500)

    async def stream_gen(model: str, contents: str) -> AsyncIterator[Any]:
        nonlocal call_count
        call_count += 1
        idx = call_count

        async def _iter() -> AsyncIterator[Any]:
            yield make_response("streamed ", 0, 0)
            yield make_response(f"#{idx}", 1000, 500)

        return _iter()

    fake = FakeClient(generate_fn=generate, stream_fn=stream_gen)
    settings = make_settings(tmp_path, cache_seconds=3600.0)
    app = create_app(settings=settings, client=fake, clock=fake_clock)

    with TestClient(app) as tc:
        # 1. Miss (non-streaming)
        r1 = tc.post("/ask", json={"question": "q1"})
        assert r1.json() == {"answer": "answer #1"}
        assert call_count == 1

        # 2. Hit (non-streaming) after 3599s
        now += 3599.0
        r2 = tc.post("/ask", json={"question": "q1"})
        assert r2.json() == {"answer": "answer #1"}
        assert call_count == 1

        # 3. Hit (streaming) on same cached question
        r3 = tc.post("/ask", json={"question": "q1", "stream": True})
        assert parse_sse(r3.text) == ['{"text": "answer #1"}', "[DONE]"]
        assert call_count == 1

        # 4. Expire after 3600s total -> miss again
        now += 2.0
        r4 = tc.post("/ask", json={"question": "q1"})
        assert r4.json() == {"answer": "answer #2"}
        assert call_count == 2

        # 5. Streaming miss caches for subsequent non-streaming hit
        r5 = tc.post("/ask", json={"question": "q2", "stream": True})
        assert parse_sse(r5.text) == [
            '{"text": "streamed "}',
            '{"text": "#3"}',
            "[DONE]",
        ]
        assert call_count == 3

        r6 = tc.post("/ask", json={"question": "q2"})
        assert r6.json() == {"answer": "streamed #3"}
        assert call_count == 3

        # 3 paid calls * 0.002 = 0.006
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(0.006)

    logs = read_log_lines(settings.log_file)
    assert len(logs) == 6
    assert sum(row["cost_usd"] for row in logs) == pytest.approx(0.006)
    assert [row["cached"] for row in logs] == [False, True, True, False, False, True]


def test_thoughts_tokens_included_in_output_cost(tmp_path: Path) -> None:
    async def generate(model: str, contents: str) -> types.GenerateContentResponse:
        return make_response("deep answer", 1000, 500, thoughts_tokens=500)

    fake = FakeClient(generate_fn=generate)
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=fake)

    with TestClient(app) as tc:
        resp = tc.post("/ask", json={"question": "think"})
        assert resp.status_code == 200
        # (1000 * 1.0 + (500 + 500) * 2.0) / 1_000_000 = 0.003
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(0.003)


def test_settings_from_env_and_genai_client_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    log_path = str(tmp_path / "env.jsonl")
    monkeypatch.setenv("FIRST_MODEL", "gemini-a")
    monkeypatch.setenv("SECOND_MODEL", "gemini-b")
    monkeypatch.setenv("FIRST_PRICE_IN", "0.3")
    monkeypatch.setenv("FIRST_PRICE_OUT", "2.5")
    monkeypatch.setenv("SECOND_PRICE_IN", "0.1")
    monkeypatch.setenv("SECOND_PRICE_OUT", "0.4")
    monkeypatch.delenv("CACHE_SECONDS", raising=False)
    monkeypatch.setenv("LOG_FILE", log_path)
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-key")
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", "http://127.0.0.1:9999")

    cfg = Settings.from_env()
    assert cfg.first_model == "gemini-a"
    assert cfg.second_model == "gemini-b"
    assert cfg.first_price_in == 0.3
    assert cfg.first_price_out == 2.5
    assert cfg.second_price_in == 0.1
    assert cfg.second_price_out == 0.4
    assert cfg.cache_seconds == 3600.0
    assert cfg.log_file == log_path
    assert cfg.hedge_delay_seconds == 2.0

    # Verify google-genai reads GEMINI_API_KEY and GOOGLE_GEMINI_BASE_URL by itself
    client = genai.Client()
    assert client._api_client.api_key == "dummy-key"
    assert client._api_client._http_options.base_url == "http://127.0.0.1:9999"


def test_real_google_genai_sdk_with_mock_transport(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "streamGenerateContent" in str(request.url):
            c1 = json.dumps(
                {
                    "candidates": [
                        {"content": {"parts": [{"text": "part1 "}], "role": "model"}}
                    ]
                }
            )
            c2 = json.dumps(
                {
                    "candidates": [
                        {"content": {"parts": [{"text": "part2"}], "role": "model"}}
                    ],
                    "usageMetadata": {
                        "promptTokenCount": 1000,
                        "candidatesTokenCount": 500,
                    },
                }
            )
            body = f"data: {c1}\r\n\r\ndata: {c2}\r\n\r\n"
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                content=body.encode("utf-8"),
            )
        payload = {
            "candidates": [
                {"content": {"parts": [{"text": "sdk reply"}], "role": "model"}}
            ],
            "usageMetadata": {"promptTokenCount": 2000, "candidatesTokenCount": 1000},
        }
        return httpx.Response(200, json=payload)

    hc = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    real_client = genai.Client(
        api_key="dummy-key",
        http_options=types.HttpOptions(httpx_async_client=hc),
    )
    settings = make_settings(tmp_path)
    app = create_app(settings=settings, client=real_client)

    with TestClient(app) as tc:
        r1 = tc.post("/ask", json={"question": "hello sdk"})
        assert r1.status_code == 200
        assert r1.json() == {"answer": "sdk reply"}

        r2 = tc.post("/ask", json={"question": "stream sdk", "stream": True})
        assert r2.status_code == 200
        assert parse_sse(r2.text) == [
            '{"text": "part1 "}',
            '{"text": "part2"}',
            "[DONE]",
        ]

        # 0.004 + 0.002 = 0.006
        assert tc.get("/stats").json()["total_cost_usd"] == pytest.approx(0.006)

    logs = read_log_lines(settings.log_file)
    assert len(logs) == 2
    assert sum(row["cost_usd"] for row in logs) == pytest.approx(0.006)

