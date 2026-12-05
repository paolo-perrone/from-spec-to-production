"""Part 2: the endpoints, validation and the 502 (SPEC.md, section 1)."""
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
