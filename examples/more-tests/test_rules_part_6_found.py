"""3 tests for the 3 faults Part 6's checker let through (shift/second/record/README.txt), for any change that calls both models at once.

The code here passes them, because it makes one call at a time. The second shift's change fails all 3. Copy this file into your own
copy's tests/, read it, and commit it yourself, as with the files beside it. They time real calls, 2 seconds at most each, on a fake backend.
"""
import dataclasses
import json
import logging
import time

import pytest
from fastapi.testclient import TestClient

from conftest import FAST, STRONG
from gateway.app import create_app
from gateway.backends import BlockedError, Completion

SLOW, QUICK = 1.5, 0.02   # seconds: a second call that starts before the first ends is over long before it


class TimedBackend:
    """Each model takes the seconds its plan gives, then answers, is blocked, or raises an error the gateway doesn't know."""

    def __init__(self, plan):
        self.plan, self.answered = plan, []

    def generate(self, model, prompt, max_tokens):
        seconds, how = self.plan[model]
        time.sleep(seconds)
        if how == "blocks":
            raise BlockedError("SAFETY")
        if how == "breaks":
            raise RuntimeError("not one of the gateway's own errors")
        self.answered.append(model)
        return Completion(text="ok", input_tokens=100, output_tokens=50, finish_reason="STOP")


class Lines(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines = []

    def emit(self, record):
        self.lines.append(json.loads(record.getMessage()))


@pytest.fixture
def ask(config):
    """One request for the fast model: its status, its log lines, /metrics, and what each model's answers cost."""
    def go(plan):
        backend, log = TimedBackend(plan), Lines()
        client = TestClient(create_app(backend=backend, config=dataclasses.replace(config, model_timeout_s=1.0)), raise_server_exceptions=False)
        logging.getLogger("gateway").addHandler(log)
        try:
            status = client.post("/v1/generate", json={"prompt": "hi", "quality": "fast"}).status_code
        finally:
            logging.getLogger("gateway").removeHandler(log)
        paid = {m: backend.answered.count(m) * (100 * config.prices[m].input_per_m + 50 * config.prices[m].output_per_m) / 1e6
                for m in (FAST, STRONG)}
        return status, log.lines, client.get("/metrics").json(), paid
    return go


def test_metrics_hold_the_cost_the_log_line_holds_when_a_block_comes_late(ask):
    status, lines, metrics, paid = ask({FAST: (SLOW, "blocks"), STRONG: (QUICK, "answers")})
    assert status == 400 and len(lines) == 1
    assert metrics["cost_usd_total"] == pytest.approx(lines[0]["cost_usd"]) == pytest.approx(sum(paid.values()))


def test_each_calls_cost_is_filed_under_the_model_that_made_it(ask):
    status, _, metrics, paid = ask({FAST: (SLOW, "answers"), STRONG: (QUICK, "answers")})
    assert status == 200
    assert {m: x["cost_usd"] for m, x in metrics["by_model"].items() if x["cost_usd"]} == pytest.approx({m: c for m, c in paid.items() if c})


def test_an_unknown_error_in_one_call_leaves_the_other_models_answer_and_one_log_line(ask):
    status, lines, _, _ = ask({FAST: (SLOW, "answers"), STRONG: (QUICK, "breaks")})
    assert status == 200 and len(lines) == 1
