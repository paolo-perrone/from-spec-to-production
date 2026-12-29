"""The third call (SPEC.md section 2, rule 5) and the time each failed call ran (section 4, rule 5)."""
import json

import pytest
from fastapi.testclient import TestClient

from conftest import FAST, STRONG, generate
from gateway.app import create_app
from gateway.config import GatewayConfig

TURNED_AWAY = "ClientError 429"
OUT_OF_TIME = "ServerError 504"


class FakeSleep:
    """Records each wait and moves the fake clock by it, so no test waits."""

    def __init__(self, clock):
        self.clock = clock
        self.waits = []

    def __call__(self, seconds):
        self.waits.append(seconds)
        self.clock.advance(seconds)


@pytest.fixture
def sleep(clock):
    return FakeSleep(clock)


@pytest.fixture
def retry_client(backend, config, clock, sleep):
    return TestClient(create_app(backend=backend, config=config, clock=clock, sleep=sleep))


def last_line(caplog):
    return json.loads([r.getMessage() for r in caplog.records if r.name == "gateway"][-1])


def test_two_calls_turned_away_early_get_one_more_call_after_the_wait(retry_client, backend, sleep):
    backend.reasons = [TURNED_AWAY, TURNED_AWAY, None]
    r = generate(retry_client, "turned away twice", quality="fast")
    assert r.status_code == 200
    assert [c[0] for c in backend.calls] == [FAST, STRONG, FAST]
    assert sleep.waits == [2]
    assert r.json()["model"] == FAST
    assert r.json()["fallback"] is False


def test_a_saved_request_logs_both_failed_calls_and_a_warning(retry_client, backend, caplog):
    backend.reasons = [TURNED_AWAY, TURNED_AWAY, None]
    with caplog.at_level("INFO", logger="gateway"):
        generate(retry_client, "turned away twice", quality="fast")
    entry = last_line(caplog)
    assert entry["status"] == 200
    assert entry["severity"] == "WARNING"
    assert [(e["model"], e["reason"]) for e in entry["errors"]] == [(FAST, TURNED_AWAY), (STRONG, TURNED_AWAY)]


def test_a_third_call_that_fails_returns_502_with_three_errors(retry_client, backend, caplog):
    backend.reasons = [TURNED_AWAY, TURNED_AWAY, TURNED_AWAY]
    with caplog.at_level("INFO", logger="gateway"):
        r = generate(retry_client, "turned away three times", quality="fast")
    assert r.status_code == 502
    assert [c[0] for c in backend.calls] == [FAST, STRONG, FAST]
    assert [e["model"] for e in last_line(caplog)["errors"]] == [FAST, STRONG, FAST]


def test_no_third_call_once_60_seconds_have_passed(retry_client, backend, sleep):
    backend.reasons = [TURNED_AWAY, TURNED_AWAY, None]
    backend.latency_s = {FAST: 40, STRONG: 25}
    r = generate(retry_client, "turned away late", quality="fast")
    assert r.status_code == 502
    assert [c[0] for c in backend.calls] == [FAST, STRONG]
    assert sleep.waits == []


def two_calls(retry_client, backend, sleep, reasons):
    backend.reasons = reasons + [None]
    r = generate(retry_client, "one call out of time", quality="fast")
    return r.status_code, [c[0] for c in backend.calls], sleep.waits


def test_out_of_time_then_turned_away_is_not_tried_again(retry_client, backend, sleep):
    assert two_calls(retry_client, backend, sleep, [OUT_OF_TIME, TURNED_AWAY]) == (502, [FAST, STRONG], [])


def test_turned_away_then_out_of_time_is_not_tried_again(retry_client, backend, sleep):
    assert two_calls(retry_client, backend, sleep, [TURNED_AWAY, OUT_OF_TIME]) == (502, [FAST, STRONG], [])


def test_two_calls_out_of_time_are_not_tried_again(retry_client, backend, sleep):
    assert two_calls(retry_client, backend, sleep, [OUT_OF_TIME, OUT_OF_TIME]) == (502, [FAST, STRONG], [])


def test_errors_hold_how_long_each_failed_call_ran(retry_client, backend, caplog):
    backend.reasons = [TURNED_AWAY, OUT_OF_TIME]
    backend.latency_s = {FAST: 3, STRONG: 5}
    with caplog.at_level("INFO", logger="gateway"):
        generate(retry_client, "one of each", quality="fast")
    assert last_line(caplog)["errors"] == [{"model": FAST, "reason": TURNED_AWAY, "ms": 3000},
                                           {"model": STRONG, "reason": OUT_OF_TIME, "ms": 5000}]


def test_the_retry_settings_have_defaults_and_come_from_the_environment():
    env = {"FAST_MODEL": FAST, "STRONG_MODEL": STRONG, "FAST_PRICE_IN": "1", "FAST_PRICE_OUT": "2",
           "STRONG_PRICE_IN": "10", "STRONG_PRICE_OUT": "20"}
    config = GatewayConfig.from_env(env)
    assert (config.retry_within_s, config.retry_wait_s) == (60, 2)
    config = GatewayConfig.from_env({**env, "RETRY_WITHIN_S": "30", "RETRY_WAIT_S": "1"})
    assert (config.retry_within_s, config.retry_wait_s) == (30, 1)
