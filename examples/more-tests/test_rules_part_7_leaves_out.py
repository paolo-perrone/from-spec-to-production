"""7 rules of the third call that tests/test_retry.py leaves out (SPEC.md, sections 1 to 4 and 6). The gateway follows them all.

Our 9 tests passed while each of these was broken, one at a time. Copy this file into your own copy's tests/, read it, and commit it yourself.
"""
import json

import pytest
from fastapi.testclient import TestClient

from conftest import FAST, STRONG, generate
from gateway.app import create_app
from gateway.backends import BlockedError

TURNED_AWAY = "ClientError 429"


def gateway(backend, config, clock, **settings):
    """The gateway on a sleep that moves the fake clock, and the list of its waits."""
    waits = []

    def sleep(seconds):
        waits.append(seconds)
        clock.advance(seconds)

    for name, value in settings.items():
        object.__setattr__(config, name, value)
    return TestClient(create_app(backend=backend, config=config, clock=clock, sleep=sleep)), waits


def test_a_prompt_blocked_on_the_third_call_gets_a_400(backend, config, clock, caplog):
    client, _ = gateway(backend, config, clock)
    answer = backend.generate

    def blocks_the_third(model, prompt, max_tokens):
        if len(backend.calls) == 2:
            backend.calls.append((model, prompt, max_tokens))
            raise BlockedError("SAFETY")
        return answer(model, prompt, max_tokens)

    backend.generate, backend.reasons = blocks_the_third, [TURNED_AWAY, TURNED_AWAY]
    with caplog.at_level("INFO", logger="gateway"):
        r = generate(client, "blocked late", quality="fast")
    assert (r.status_code, r.json()["error"], len(backend.calls)) == (400, "blocked", 3)
    entry = json.loads([x.getMessage() for x in caplog.records if x.name == "gateway"][-1])
    assert (entry["status"], len(entry["errors"])) == (400, 2)


def test_only_a_429_gets_a_third_call(backend, config, clock):
    client, waits = gateway(backend, config, clock)
    backend.reasons = ["ClientError 403", "ClientError 403", None]
    assert generate(client, "not allowed", quality="fast").status_code == 502
    assert waits == [] and len(backend.calls) == 2


def test_at_60_seconds_exactly_there_is_no_third_call(backend, config, clock):
    client, waits = gateway(backend, config, clock)
    backend.reasons, backend.latency_s = [TURNED_AWAY, TURNED_AWAY, None], {FAST: 30, STRONG: 30}
    assert generate(client, "at the limit", quality="fast").status_code == 502
    assert waits == []


def test_the_wait_is_the_setting(backend, config, clock):
    client, waits = gateway(backend, config, clock, retry_wait_s=7)
    backend.reasons = [TURNED_AWAY, TURNED_AWAY, None]
    assert generate(client, "a longer wait", quality="fast").status_code == 200
    assert waits == [7]


def test_the_limit_is_the_setting(backend, config, clock):
    client, waits = gateway(backend, config, clock, retry_within_s=10)
    backend.reasons, backend.latency_s = [TURNED_AWAY, TURNED_AWAY, None], {FAST: 10, STRONG: 10}
    assert generate(client, "a shorter limit", quality="fast").status_code == 502
    assert waits == []


def test_the_third_calls_answer_is_paid_for(backend, config, clock):
    client, _ = gateway(backend, config, clock)
    backend.reasons = [TURNED_AWAY, TURNED_AWAY, None]
    cost = generate(client, "saved", quality="fast").json()["cost_usd"]
    assert cost == pytest.approx((100 * 1.0 + 50 * 2.0) / 1_000_000)  # the fast model's prices and tokens, from conftest.py
    assert client.get("/metrics").json()["by_model"][FAST]["cost_usd"] == pytest.approx(cost)


def test_the_third_calls_answer_is_cached(backend, config, clock):
    client, _ = gateway(backend, config, clock)
    backend.reasons = [TURNED_AWAY, TURNED_AWAY, None]
    generate(client, "saved", quality="fast")
    again = generate(client, "saved", quality="fast").json()
    assert again["cached"] is True and len(backend.calls) == 3
