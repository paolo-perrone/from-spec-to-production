"""24 rules of SPEC.md that none of Part 1's 52 tests checks, one test each.

Not part of the course's own count of tests. To hold your agent to them too, copy this file into tests/, read it, and
commit it yourself before you hand the repo over. docs/part-1-rules-and-tests.md says how the 24 were found.
"""
import json
import logging
import os
import subprocess
import sys
from dataclasses import replace

import pytest
from conftest import FAST, STRONG, FakeBackend, generate
from fastapi.testclient import TestClient
from gateway.app import create_app


def entries(caplog):
    return [json.loads(r.getMessage()) for r in caplog.records if r.name == "gateway"]


def with_id(client, request_id, **body):
    return client.post("/v1/generate", json={"prompt": "hi", **body}, headers={"X-Request-ID": request_id})


# Section 1

def test_a_prompt_over_32000_characters_is_rejected_and_one_at_the_limit_is_not(client):
    assert generate(client, "x" * 32_001).status_code == 422
    assert generate(client, "x" * 32_000).status_code == 200


def test_max_tokens_under_1_is_rejected(client):
    assert generate(client, max_tokens=0).status_code == 422


def test_max_tokens_is_256_when_the_request_names_none(client, backend):
    generate(client)
    assert backend.calls[0][2] == 256


def test_quality_is_auto_when_the_request_names_none(client):
    assert generate(client, "short").json()["model"] == FAST
    assert generate(client, "x" * 8_004).json()["model"] == STRONG


def test_a_400_carries_the_request_id(client, backend):
    backend.blocked = {FAST, STRONG}
    assert with_id(client, "abc-1").json()["request_id"] == "abc-1"


def test_a_502_carries_the_request_id(client, backend):
    backend.failing = {FAST, STRONG}
    assert with_id(client, "abc-2").json()["request_id"] == "abc-2"


def test_a_502_carries_an_error_name_and_a_request_id_and_nothing_else(client, backend):
    backend.failing = {FAST, STRONG}
    r = generate(client)
    assert set(r.json()) == {"error", "request_id"}
    assert "unavailable" not in r.text.replace("upstream_unavailable", "")  # the fake models' own message


def test_metrics_count_a_request_that_failed(client, backend):
    backend.failing = {FAST, STRONG}
    generate(client)
    assert client.get("/metrics").json()["requests"] == 1


# Section 2

def test_the_limit_for_auto_is_read_from_the_config(backend, config, clock):
    client = TestClient(create_app(backend=backend, config=replace(config, auto_strong_above_tokens=10), clock=clock))
    assert generate(client, "x" * 41, quality="auto").json()["model"] == STRONG
    assert generate(client, "x" * 40, quality="auto").json()["model"] == FAST


def test_a_failing_strong_model_falls_back_to_the_fast_model(client, backend):
    backend.failing = {STRONG}
    body = generate(client, quality="best").json()
    assert (body["model"], body["fallback"]) == (FAST, True)


# Section 3

def test_an_answer_after_a_fallback_is_found_again_under_the_routed_model(client, backend):
    backend.failing = {FAST}
    generate(client, "same question", quality="fast")
    assert generate(client, "same question", quality="fast").json()["cached"] is True
    assert [call[0] for call in backend.calls] == [FAST, STRONG]


def test_a_prompt_that_differs_by_one_character_is_a_miss(client, backend):
    for prompt in ("same question", "Same question", "same question "):
        assert generate(client, prompt).json()["cached"] is False
    assert len(backend.calls) == 3


def test_the_caches_lifetime_is_read_from_the_config(backend, config, clock):
    client = TestClient(create_app(backend=backend, config=replace(config, cache_ttl_seconds=10), clock=clock))
    generate(client, "same question")
    clock.advance(11)
    assert generate(client, "same question").json()["cached"] is False


# Section 4

def test_a_cache_hit_writes_its_log_line(client, caplog):
    with caplog.at_level(logging.INFO, logger="gateway"):
        generate(client, "same question")
        generate(client, "same question")
    assert [e["cached"] for e in entries(caplog)] == [False, True]


def test_a_blocked_prompt_writes_its_log_line(client, backend, caplog):
    backend.blocked = {FAST, STRONG}
    with caplog.at_level(logging.INFO, logger="gateway"):
        generate(client)
    assert [e["status"] for e in entries(caplog)] == [400]


def test_a_blocked_prompt_logs_a_warning(client, backend, caplog):
    backend.blocked = {FAST, STRONG}
    with caplog.at_level(logging.INFO, logger="gateway"):
        generate(client)
    assert {e["severity"] for e in entries(caplog)} == {"WARNING"}


def test_the_log_line_names_the_model_version_that_answered(config, clock, caplog):
    class Versioned(FakeBackend):
        def generate(self, model, prompt, max_tokens):
            return replace(super().generate(model, prompt, max_tokens), model_version="fast-model-001")

    with caplog.at_level(logging.INFO, logger="gateway"):
        generate(TestClient(create_app(backend=Versioned(clock), config=config, clock=clock)))
    assert entries(caplog)[0]["model_version"] == "fast-model-001"


def test_the_log_line_goes_to_stdout():
    script = ("import conftest\nfrom fastapi.testclient import TestClient\nfrom gateway.app import create_app\n"
              "from gateway.config import GatewayConfig, ModelPrice\nclock = conftest.FakeClock()\n"
              "price = ModelPrice(1.0, 1.0)\n"
              "config = GatewayConfig('fast-model', 'strong-model', {'fast-model': price, 'strong-model': price})\n"
              "client = TestClient(create_app(backend=conftest.FakeBackend(clock), config=config, clock=clock))\n"
              "conftest.generate(client)\n")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([os.path.dirname(__file__), os.getcwd()])}
    r = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    assert [json.loads(line)["status"] for line in r.stdout.splitlines() if line.startswith("{")] == [200]


def test_a_request_id_of_64_characters_is_kept_and_a_longer_one_is_replaced(client):
    assert with_id(client, "a" * 64).json()["request_id"] == "a" * 64
    assert with_id(client, "a" * 65).json()["request_id"] != "a" * 65


def test_the_request_id_header_comes_back_on_a_400_and_a_502(client, backend):
    backend.blocked = {FAST, STRONG}
    assert with_id(client, "abc-3").headers["X-Request-ID"] == "abc-3"
    backend.blocked, backend.failing = set(), {FAST, STRONG}
    assert with_id(client, "abc-4").headers["X-Request-ID"] == "abc-4"


# Section 6

def test_cache_ttl_seconds_overrides_the_default():
    from gateway.config import from_env
    from test_config import ENV

    assert from_env({**ENV, "CACHE_TTL_SECONDS": "60"}).cache_ttl_seconds == 60


# Section 7

def test_the_callers_max_tokens_reaches_the_model(client, backend):
    generate(client, max_tokens=77)
    assert backend.calls[0][2] == 77


def test_the_gateway_sets_no_sampling_parameters():
    from gateway.gemini import GeminiBackend
    from test_gemini import fake_client

    client = fake_client()
    GeminiBackend(client, timeout_s=20).generate("fast-model", "hello", 64)
    config = client.models.calls[0]["config"]
    assert (config.temperature, config.top_p, config.top_k) == (None, None, None)


def test_every_finish_reason_the_spec_lists_is_a_block():
    from gateway.backends import BlockedError
    from gateway.gemini import GeminiBackend
    from test_gemini import fake_client

    for reason in ("SAFETY", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "RECITATION", "MODEL_ARMOR"):
        with pytest.raises(BlockedError, match=reason):
            GeminiBackend(fake_client(text=None, finish_reason=reason), timeout_s=20).generate("fast-model", "hi", 64)
