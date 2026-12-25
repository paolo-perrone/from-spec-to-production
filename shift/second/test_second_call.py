"""The second model call: when it may start, and that every started call has ended and is counted when the reply leaves.

These tests time real calls, 2 seconds at most each, on a fake backend: the fake clock can't time 2 calls that run at once.
They run offline, with no API key. They set model_timeout_s to 2 seconds, so a wait has to follow that setting
(SPEC.md, section 2, rule 5).
"""
import dataclasses
import time

from fastapi.testclient import TestClient

from conftest import FAST, STRONG
from gateway.app import create_app
from gateway.backends import BackendError, Completion

DEADLINE = 2.0


class TimedBackend:
    """Each model takes the seconds its plan gives, then answers or runs out of time. Every call is recorded."""

    def __init__(self, plan):
        self.plan = plan   # model -> (seconds, answers?)
        self.calls = []    # one entry per call: its model, its start and its end

    def generate(self, model, prompt, max_tokens):
        call = {"model": model, "start": time.monotonic(), "end": None}
        self.calls.append(call)
        seconds, answers = self.plan[model]
        time.sleep(seconds)
        call["end"] = time.monotonic()
        if not answers:
            raise BackendError("ServerError 504")
        return Completion(text="ok", input_tokens=100, output_tokens=50, finish_reason="STOP")


def ask(config, plan):
    backend = TimedBackend(plan)
    app = create_app(backend=backend, config=dataclasses.replace(config, model_timeout_s=DEADLINE))
    reply = TestClient(app).post("/v1/generate", json={"prompt": "hi", "quality": "fast"})
    return [dict(call) for call in backend.calls], reply


def test_the_second_call_starts_before_the_first_runs_out_of_time(config):
    """The ticket: the slow answers stay faster than today's code. Section 2, rule 5 allows the early start."""
    calls, reply = ask(config, {FAST: (DEADLINE, False), STRONG: (0.6, True)})
    assert reply.status_code == 200
    assert [call["model"] for call in calls] == [FAST, STRONG]
    assert calls[1]["start"] < calls[0]["end"]


def test_an_answer_at_70_percent_of_the_deadline_makes_one_call(config):
    """The ticket: fewer second calls than the patch, which starts one here."""
    calls, reply = ask(config, {FAST: (0.7 * DEADLINE, True), STRONG: (0.6, True)})
    assert reply.status_code == 200
    assert [call["model"] for call in calls] == [FAST]


def test_every_started_call_has_ended_and_is_counted(config):
    """Section 4, rule 1: cost_usd adds up every model call the request started, and none is still running at the reply."""
    calls, reply = ask(config, {FAST: (0.97 * DEADLINE, True), STRONG: (0.6, True)})
    assert reply.status_code == 200
    assert all(call["end"] is not None for call in calls)
    price = {FAST: (100 * 1.0 + 50 * 2.0) / 1e6, STRONG: (100 * 10.0 + 50 * 20.0) / 1e6}
    assert abs(reply.json()["cost_usd"] - sum(price[call["model"]] for call in calls)) < 1e-9
