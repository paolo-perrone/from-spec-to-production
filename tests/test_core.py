"""Part 2: the endpoints, validation and the 502 (SPEC.md, section 1)."""
import pytest

from conftest import FAST, STRONG, generate


def test_healthz_is_ok(client):
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_generate_returns_the_model_answer(client, backend):
    backend.replies["hello"] = "hi there"
    r = generate(client, "hello")
    assert r.status_code == 200
    body = r.json()
    assert body["text"] == "hi there"
    assert body["model"] in {FAST, STRONG}
    assert body["request_id"]


def test_empty_prompt_is_rejected(client):
    assert generate(client, "").status_code == 422


def test_max_tokens_over_the_limit_is_rejected(client):
    assert generate(client, max_tokens=4097).status_code == 422


def test_unknown_quality_is_rejected(client):
    assert generate(client, quality="cheap").status_code == 422


def test_a_blocked_prompt_returns_400_and_is_never_retried_or_cached(client, backend):
    backend.blocked = {FAST, STRONG}
    first = generate(client, "same question", quality="fast")
    assert first.status_code == 400
    assert first.json()["error"] == "blocked"
    assert first.json()["reason"] == "SAFETY"
    assert len(backend.calls) == 1
    generate(client, "same question", quality="fast")
    assert len(backend.calls) == 2


def test_no_model_answering_returns_502_without_a_trace(client, backend):
    backend.failing = {FAST, STRONG}
    r = generate(client)
    assert r.status_code == 502
    assert r.json()["error"] == "upstream_unavailable"
    assert "Traceback" not in r.text


def test_a_fallback_answer_is_cached_under_the_routed_model(client, backend, monkeypatch):
    keys = []
    monkeypatch.setattr("gateway.cache.Cache.put", lambda self, key, text: keys.append(key))
    backend.failing = {FAST}
    assert generate(client, "same question", quality="fast").status_code == 200
    assert keys == [("same question", 256, FAST)]


def test_max_tokens_at_the_limit_is_accepted(client):
    assert generate(client, max_tokens=4096).status_code == 200


def test_missing_prompt_is_rejected(client):
    assert client.post("/v1/generate", json={}).status_code == 422


def test_non_string_prompt_is_rejected(client):
    for bad_prompt in (123, True, ["hello"], {"text": "hello"}, None):
        assert generate(client, bad_prompt).status_code == 422


def test_prompt_over_the_limit_is_rejected(client):
    assert generate(client, "x" * 32_001).status_code == 422


def test_prompt_boundaries_are_accepted(client):
    assert generate(client, "x").status_code == 200
    assert generate(client, "x" * 32_000).status_code == 200


def test_non_integer_max_tokens_is_rejected(client):
    assert generate(client, max_tokens=10.5).status_code == 422


def test_max_tokens_below_one_is_rejected(client):
    assert generate(client, max_tokens=0).status_code == 422
    assert generate(client, max_tokens=-1).status_code == 422


def test_max_tokens_boundaries_are_accepted(client):
    assert generate(client, max_tokens=1).status_code == 200
    assert generate(client, max_tokens=4096).status_code == 200


def test_max_tokens_is_forwarded_to_backend(client, backend):
    assert generate(client, "hello").status_code == 200
    assert generate(client, "hello two", max_tokens=512).status_code == 200
    assert [call[2] for call in backend.calls] == [256, 512]


def test_best_quality_is_accepted(client):
    assert generate(client, quality="best").status_code == 200


def test_200_response_includes_all_required_fields(client, backend):
    r = generate(client, "hello", quality="fast")
    assert r.status_code == 200
    body = r.json()
    assert {
        "text",
        "model",
        "cached",
        "fallback",
        "truncated",
        "latency_ms",
        "cost_usd",
        "request_id",
    } <= body.keys()
    assert body["cached"] is False
    assert body["fallback"] is False
    assert body["truncated"] is False
    assert (
        isinstance(body["latency_ms"], (int, float))
        and not isinstance(body["latency_ms"], bool)
        and body["latency_ms"] >= 0
    )
    assert (
        isinstance(body["cost_usd"], (int, float))
        and not isinstance(body["cost_usd"], bool)
        and body["cost_usd"] >= 0
    )


def test_cached_200_response_includes_all_required_fields(client, backend, monkeypatch):
    monkeypatch.setattr("gateway.cache.Cache.get", lambda self, key: "cached answer")
    r = generate(client, "hello", quality="fast")
    assert r.status_code == 200
    body = r.json()
    assert {
        "text",
        "model",
        "cached",
        "fallback",
        "truncated",
        "latency_ms",
        "cost_usd",
        "request_id",
    } <= body.keys()
    assert body["text"] == "cached answer"
    assert body["model"] == FAST
    assert body["cached"] is True
    assert body["fallback"] is False
    assert body["truncated"] is False
    assert (
        isinstance(body["latency_ms"], (int, float))
        and not isinstance(body["latency_ms"], bool)
        and body["latency_ms"] >= 0
    )
    assert body["cost_usd"] == 0.0
    assert body["request_id"]
    assert backend.calls == []


def test_max_tokens_finish_reason_sets_truncated_true(client, backend):
    backend.finish_reason = "MAX_TOKENS"
    r = generate(client, "hello", quality="fast")
    assert r.status_code == 200
    assert r.json()["truncated"] is True


def test_blocked_400_body_includes_request_id(client, backend):
    backend.blocked = {FAST, STRONG}
    r = generate(client, "blocked prompt", quality="fast")
    assert r.status_code == 400
    body = r.json()
    assert body["error"] == "blocked"
    assert isinstance(body.get("request_id"), str) and body["request_id"]


def test_502_body_includes_request_id(client, backend):
    backend.failing = {FAST, STRONG}
    r = generate(client, "failing prompt", quality="fast")
    assert r.status_code == 502
    body = r.json()
    assert body["error"] == "upstream_unavailable"
    assert isinstance(body.get("request_id"), str) and body["request_id"]


def test_blocked_request_never_calls_cache_put(client, backend, monkeypatch):
    puts = []
    monkeypatch.setattr("gateway.cache.Cache.put", lambda self, key, text: puts.append((key, text)))
    backend.blocked = {FAST, STRONG}
    r = generate(client, "blocked prompt", quality="fast")
    assert r.status_code == 400
    assert puts == []


def test_metrics_returns_initial_shape_and_updates_after_requests(client, backend):
    r0 = client.get("/metrics")
    assert r0.status_code == 200
    m0 = r0.json()
    assert {
        "requests",
        "cache_hits",
        "cache_hit_rate",
        "p50_ms",
        "p99_ms",
        "cost_usd_total",
        "by_model",
    } <= m0.keys()
    assert m0["requests"] == 0
    assert m0["cache_hits"] == 0
    assert m0["cache_hit_rate"] == 0.0
    assert m0["p50_ms"] == 0.0
    assert m0["p99_ms"] == 0.0
    assert m0["cost_usd_total"] == 0.0
    assert {FAST, STRONG} <= m0["by_model"].keys()
    assert m0["by_model"][FAST] == {"requests": 0, "cost_usd": 0.0}
    assert m0["by_model"][STRONG] == {"requests": 0, "cost_usd": 0.0}

    assert generate(client, "one", quality="fast").status_code == 200
    assert generate(client, "two", quality="fast").status_code == 200
    r1 = client.get("/metrics")
    assert r1.status_code == 200
    m1 = r1.json()
    assert m1["requests"] == 2
    assert m1["cache_hits"] == 0
    assert m1["cache_hit_rate"] == 0.0
    assert m1["p50_ms"] > 0
    assert m1["p99_ms"] > 0
    assert m1["cost_usd_total"] > 0
    assert m1["by_model"][FAST]["requests"] == 2
    assert m1["by_model"][FAST]["cost_usd"] == pytest.approx(m1["cost_usd_total"])
    assert m1["by_model"][STRONG] == {"requests": 0, "cost_usd": 0.0}


def test_metrics_counts_cache_hits_and_fallback_model(client, backend, monkeypatch):
    cache_replies = iter([None, "cached answer", None])
    monkeypatch.setattr("gateway.cache.Cache.get", lambda self, key: next(cache_replies))

    assert generate(client, "one", quality="fast").status_code == 200
    assert generate(client, "one", quality="fast").status_code == 200
    backend.failing = {FAST}
    assert generate(client, "two", quality="fast").status_code == 200

    m = client.get("/metrics").json()
    assert m["requests"] == 3
    assert m["cache_hits"] == 1
    assert m["cache_hit_rate"] == pytest.approx(1 / 3)
    assert m["by_model"][FAST]["requests"] == 2
    assert m["by_model"][STRONG]["requests"] == 1
    assert m["by_model"][STRONG]["cost_usd"] > 0


def test_generate_delegates_to_choose_model_and_defaults_quality_to_auto(
    client, backend, config, monkeypatch
):
    import gateway.app as gateway_app
    import gateway.routing as gateway_routing

    calls = []

    def spy_choose_model(quality, prompt, cfg):
        calls.append((quality, prompt, cfg))
        return STRONG if quality in ("auto", "best") else FAST

    monkeypatch.setattr(gateway_routing, "choose_model", spy_choose_model)
    if hasattr(gateway_app, "choose_model"):
        monkeypatch.setattr(gateway_app, "choose_model", spy_choose_model)

    r_default = client.post("/v1/generate", json={"prompt": "default q"})
    assert r_default.status_code == 200
    assert r_default.json()["model"] == STRONG

    r_fast = generate(client, "fast q", quality="fast")
    assert r_fast.status_code == 200
    assert r_fast.json()["model"] == FAST

    r_best = generate(client, "best q", quality="best")
    assert r_best.status_code == 200
    assert r_best.json()["model"] == STRONG

    assert calls == [
        ("auto", "default q", config),
        ("fast", "fast q", config),
        ("best", "best q", config),
    ]
    assert [c[0] for c in backend.calls] == [STRONG, FAST, STRONG]


def test_fallback_delegates_to_other_model(client, backend, config, monkeypatch):
    import gateway.app as gateway_app
    import gateway.routing as gateway_routing

    real_other_model = gateway_routing.other_model
    other_calls = []

    def spy_choose_model(quality, prompt, cfg):
        return STRONG

    def spy_other_model(model, cfg):
        other_calls.append((model, cfg))
        return real_other_model(model, cfg)

    monkeypatch.setattr(gateway_routing, "choose_model", spy_choose_model)
    if hasattr(gateway_app, "choose_model"):
        monkeypatch.setattr(gateway_app, "choose_model", spy_choose_model)
    monkeypatch.setattr(gateway_routing, "other_model", spy_other_model)
    if hasattr(gateway_app, "other_model"):
        monkeypatch.setattr(gateway_app, "other_model", spy_other_model)

    backend.failing = {STRONG}
    r = generate(client, "fallback check", quality="best")
    assert r.status_code == 200
    assert other_calls == [(STRONG, config)]
    assert [c[0] for c in backend.calls] == [STRONG, FAST]
    assert r.json()["model"] == FAST


def test_retries_at_most_once_when_both_models_fail(client, backend):
    backend.failing = {FAST, STRONG}
    r = generate(client, "fail both", quality="fast")
    assert r.status_code == 502
    assert [c[0] for c in backend.calls] == [FAST, STRONG]


def test_fallback_response_reports_fallback_model_and_flag(client, backend):
    r_primary = generate(client, "primary ok", quality="fast")
    assert r_primary.status_code == 200
    primary_body = r_primary.json()
    assert primary_body["model"] == FAST
    assert primary_body["fallback"] is False
    assert len(backend.calls) == 1

    backend.failing = {FAST}
    r_fallback = generate(client, "fallback ok", quality="fast")
    assert r_fallback.status_code == 200
    fallback_body = r_fallback.json()
    assert fallback_body["model"] == STRONG
    assert fallback_body["fallback"] is True
    assert [c[0] for c in backend.calls] == [FAST, FAST, STRONG]
