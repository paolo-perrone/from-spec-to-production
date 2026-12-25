"""Integration tests for GeminiGateway, GoogleGenAIProvider, cost ledger, and FastAPI endpoints."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from gemini_gateway.api import create_app
from gemini_gateway.config import GatewayConfig
from gemini_gateway.gateway import GeminiGateway
from gemini_gateway.models import GatewayRequest, TokenUsage
from gemini_gateway.provider import GoogleGenAIProvider, MockGeminiProvider, ProviderError, ProviderResult


class FlakyFastProvider:
    """Fails on fast model and succeeds on strong model to verify fallback."""

    def __init__(self, fail_all: bool = False) -> None:
        self.calls: list[str] = []
        self.fail_all = fail_all

    def generate(self, model: str, request: GatewayRequest) -> ProviderResult:
        self.calls.append(model)
        if self.fail_all or "flash" in model:
            raise ProviderError(f"Simulated error for {model}")
        return ProviderResult(
            text="fallback strong response",
            usage=TokenUsage(prompt_tokens=20, output_tokens=10, total_tokens=30),
            finish_reason="STOP",
        )


def test_gateway_routes_caches_and_logs_to_sqlite_and_jsonl(tmp_path: Path) -> None:
    db_path = str(tmp_path / "gateway.db")
    jsonl_path = str(tmp_path / "cost_log.jsonl")
    cfg = GatewayConfig(db_path=db_path, jsonl_log_path=jsonl_path, mock_mode=True)
    provider = MockGeminiProvider()
    gw = GeminiGateway(config=cfg, provider=provider)

    # 1. Fast route miss
    r1 = gw.generate(GatewayRequest(prompt="What is 2 + 2?", metadata={"user": "alice"}))
    assert r1.route.tier == "fast"
    assert r1.model == cfg.fast_model
    assert r1.cache_hit is False
    assert r1.cost_usd > 0
    assert r1.routing_savings_usd > 0
    assert len(provider.calls) == 1

    # 2. Repeated request -> cache HIT, zero cost, saved_cost equals r1.cost_usd
    r2 = gw.generate(GatewayRequest(prompt="What is 2 + 2?  "))
    assert r2.cache_hit is True
    assert r2.text == r1.text
    assert r2.cost_usd == 0.0
    assert r2.saved_cost_usd == r1.cost_usd
    assert len(provider.calls) == 1  # provider NOT called again

    # 3. Complex prompt -> routed to strong model
    r3 = gw.generate(
        GatewayRequest(
            prompt="Architect and debug a deadlock-free distributed consensus algorithm step by step."
        )
    )
    assert r3.route.tier == "strong"
    assert r3.model == cfg.strong_model
    assert r3.cache_hit is False
    assert r3.usage.thinking_tokens > 0
    assert len(provider.calls) == 2

    stats = gw.stats()
    assert stats.total_requests == 3
    assert stats.cache_hits == 1
    assert stats.cache_misses == 2
    assert stats.fast_requests == 2
    assert stats.strong_requests == 1
    assert stats.total_cache_savings_usd == pytest.approx(r1.cost_usd)
    assert stats.total_routing_savings_usd == pytest.approx(r1.routing_savings_usd)

    logs = gw.logs(limit=10)
    assert len(logs) == 3
    assert logs[2]["metadata"] == {"user": "alice"}

    lines = Path(jsonl_path).read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 3
    assert json.loads(lines[1])["cache_hit"] is True
    gw.close()


def test_gateway_fallback_to_strong_and_error_logging(tmp_path: Path) -> None:
    db_path = str(tmp_path / "fallback.db")
    cfg = GatewayConfig(db_path=db_path, jsonl_log_path=None, fallback_to_strong_on_error=True)
    provider = FlakyFastProvider()
    gw = GeminiGateway(config=cfg, provider=provider)

    resp = gw.generate(GatewayRequest(prompt="Hello!"))
    assert provider.calls == [cfg.fast_model, cfg.strong_model]
    assert resp.route.tier == "strong"
    assert resp.model == cfg.strong_model
    assert "Fallback from" in resp.route.reason
    gw.close()

    # Verify failed requests are still logged in cost ledger
    err_gw = GeminiGateway(
        config=GatewayConfig(db_path=":memory:", jsonl_log_path=None),
        provider=FlakyFastProvider(fail_all=True),
    )
    with pytest.raises(ProviderError):
        err_gw.generate(GatewayRequest(prompt="Hello!"))
    err_stats = err_gw.stats()
    assert err_stats.error_requests == 1
    assert err_gw.logs()[0]["status"] == "error"
    err_gw.close()


def test_google_genai_provider_builds_sdk_request_and_extracts_metadata() -> None:
    captured: dict[str, object] = {}

    class FakeModels:
        def generate_content(self, *, model, contents, config):
            captured["model"] = model
            captured["contents"] = contents
            captured["config"] = config
            return SimpleNamespace(
                text="Gemini reply",
                usage_metadata=SimpleNamespace(
                    prompt_token_count=120,
                    cached_content_token_count=20,
                    candidates_token_count=45,
                    thoughts_token_count=15,
                    total_token_count=180,
                ),
                candidates=[SimpleNamespace(finish_reason="STOP")],
            )

    fake_client = SimpleNamespace(models=FakeModels())
    provider = GoogleGenAIProvider(client=fake_client)  # type: ignore[arg-type]

    req = GatewayRequest(
        prompt="Explain caching.",
        system_instruction="Be terse.",
        temperature=0.2,
        max_output_tokens=256,
        thinking_level="low",
    )
    result = provider.generate("gemini-3.8-flash", req)
    assert result.text == "Gemini reply"
    assert result.finish_reason == "STOP"
    assert result.usage.prompt_tokens == 120
    assert result.usage.cached_input_tokens == 20
    assert result.usage.output_tokens == 45
    assert result.usage.thinking_tokens == 15
    assert result.usage.total_tokens == 180
    assert captured["model"] == "gemini-3.8-flash"
    assert captured["config"].system_instruction == "Be terse."
    assert captured["config"].temperature == 0.2
    assert captured["config"].max_output_tokens == 256


def test_fastapi_endpoints_end_to_end(tmp_path: Path) -> None:
    cfg = GatewayConfig(
        db_path=str(tmp_path / "api.db"),
        jsonl_log_path=str(tmp_path / "api_cost.jsonl"),
        mock_mode=True,
    )
    app = create_app(config=cfg)

    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["fast_model"] == cfg.fast_model

        # Native endpoint miss then hit
        r1 = client.post("/v1/generate", json={"prompt": "Capital of Italy?"})
        assert r1.status_code == 200
        assert r1.headers["X-Gateway-Cache"] == "MISS"
        assert r1.headers["X-Gateway-Tier"] == "fast"
        assert r1.json()["cache_hit"] is False

        r2 = client.post("/v1/generate", json={"prompt": "Capital of Italy?"})
        assert r2.status_code == 200
        assert r2.headers["X-Gateway-Cache"] == "HIT"
        assert r2.json()["cost_usd"] == 0.0

        # Cache-Control: no-cache bypasses cache
        r3 = client.post(
            "/v1/generate",
            json={"prompt": "Capital of Italy?"},
            headers={"Cache-Control": "no-cache"},
        )
        assert r3.status_code == 200
        assert r3.headers["X-Gateway-Cache"] == "MISS"

        # Chat-completions chat completions endpoint routing to strong model
        r4 = client.post(
            "/v1/chat/completions",
            json={
                "model": "auto",
                "messages": [
                    {
                        "role": "user",
                        "content": "Debug and prove the correctness of this consensus protocol refactor.",
                    }
                ],
            },
        )
        assert r4.status_code == 200
        body = r4.json()
        assert body["object"] == "chat.completion"
        assert body["model"] == cfg.strong_model
        assert body["gateway"]["tier"] == "strong"
        assert body["choices"][0]["message"]["role"] == "assistant"

        stats_resp = client.get("/v1/stats")
        assert stats_resp.status_code == 200
        stats_data = stats_resp.json()
        assert stats_data["total_requests"] == 4
        assert stats_data["cache_hits"] == 1
        assert stats_data["cache"]["entries"] >= 2

        logs_resp = client.get("/v1/logs?limit=2")
        assert logs_resp.status_code == 200
        assert logs_resp.json()["count"] == 2

        cleared = client.delete("/v1/cache")
        assert cleared.status_code == 200
        assert cleared.json()["removed"] >= 2


def test_cache_only_deterministic_and_api_502_error(tmp_path: Path) -> None:
    cfg = GatewayConfig(
        db_path=str(tmp_path / "det.db"),
        jsonl_log_path=None,
        cache_only_deterministic=True,
        mock_mode=True,
    )
    gw = GeminiGateway(config=cfg)
    r_creative_1 = gw.generate(GatewayRequest(prompt="Write a haiku", temperature=0.8))
    r_creative_2 = gw.generate(GatewayRequest(prompt="Write a haiku", temperature=0.8))
    assert r_creative_1.cache_hit is False
    assert r_creative_2.cache_hit is False

    r_det_1 = gw.generate(GatewayRequest(prompt="Write a haiku", temperature=0.0))
    r_det_2 = gw.generate(GatewayRequest(prompt="Write a haiku", temperature=0.0))
    assert r_det_1.cache_hit is False
    assert r_det_2.cache_hit is True
    gw.close()

    # FastAPI returns 502 Bad Gateway when upstream provider raises ProviderError
    err_gw = GeminiGateway(
        config=GatewayConfig(db_path=":memory:", jsonl_log_path=None),
        provider=FlakyFastProvider(fail_all=True),
    )
    app = create_app(gateway=err_gw)
    with TestClient(app) as client:
        resp = client.post("/v1/generate", json={"prompt": "Trigger error"})
        assert resp.status_code == 502
        assert "Simulated error" in resp.json()["detail"]
    err_gw.close()


def test_google_genai_provider_skips_thought_parts_in_fallback() -> None:
    class FakeModels:
        def generate_content(self, *, model, contents, config):
            return SimpleNamespace(
                text=None,
                usage_metadata=None,
                candidates=[
                    SimpleNamespace(
                        finish_reason="STOP",
                        content=SimpleNamespace(
                            parts=[
                                SimpleNamespace(text="internal reasoning", thought=True),
                                SimpleNamespace(text="final answer", thought=False),
                            ]
                        ),
                    )
                ],
            )

    provider = GoogleGenAIProvider(client=SimpleNamespace(models=FakeModels()))  # type: ignore[arg-type]
    result = provider.generate("gemini-3.8-flash", GatewayRequest(prompt="Hi"))
    assert result.text == "final answer"

