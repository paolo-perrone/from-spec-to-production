"""Requests that arrive together: the 2 thread-safety fixes made after Part 4, and one limit that stays. No test in tests/ sends 2
requests at once. At the tag part-3 the first 2 tests fail, until you take gateway/cache.py and gateway/app.py from main.
"""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Lock

from fastapi.testclient import TestClient

import gateway.app
from gateway.backends import Completion
from gateway.cache import Cache
from gateway.config import GatewayConfig, ModelPrice


def test_2_requests_that_meet_on_one_expired_entry_are_both_misses():
    """The second read comes in while the first is between finding the entry expired and dropping it."""
    now, inside = [0.0], []

    def clock():
        if now[0] and not inside:
            inside.append(True)
            assert cache.get("key") is None  # the other request, which drops the entry first
        return now[0]

    cache = Cache(60, clock)
    cache.put("key", "text")
    now[0] = 60.0
    assert cache.get("key") is None


PRICES = {"fast": ModelPrice(input_per_m=1.0, output_per_m=1.0), "strong": ModelPrice(input_per_m=1.0, output_per_m=1.0)}
CONFIG = GatewayConfig(fast_model="fast", strong_model="strong", prices=PRICES)


def test_every_request_adds_to_the_counters_behind_one_lock(monkeypatch):
    """A lost count needs 2 threads in the same instant, too rare to wait for, so this checks that the lock is taken."""
    taken = []

    class Recorded:
        def __init__(self):
            self.lock = Lock()

        def __enter__(self):
            taken.append(True)
            return self.lock.__enter__()

        def __exit__(self, *error):
            return self.lock.__exit__(*error)

    class Backend:
        def generate(self, model, prompt, max_tokens):
            return Completion("text", 1, 1, finish_reason="STOP")

    monkeypatch.setattr(gateway.app, "Lock", Recorded)
    client = TestClient(gateway.app.create_app(Backend(), CONFIG))
    for n in range(3):
        assert client.post("/v1/generate", json={"prompt": f"p{n}"}).status_code == 200
    assert len(taken) == client.get("/metrics").json()["requests"] == 3


def test_10_identical_requests_at_once_make_10_model_calls():
    """The limit SPEC.md, section 13, names: the cache helps once an answer is stored, and these all ask before that."""
    calls, together = [], Barrier(10, timeout=10)

    class Backend:
        def generate(self, model, prompt, max_tokens):
            calls.append(prompt)
            together.wait()  # no answer comes back before all 10 calls are in
            return Completion("text", 1, 1, finish_reason="STOP")

    with TestClient(gateway.app.create_app(Backend(), CONFIG)) as client, ThreadPoolExecutor(10) as pool:
        replies = list(pool.map(lambda _: client.post("/v1/generate", json={"prompt": "the same"}).json(), range(10)))
    assert len(calls) == 10 and not any(r["cached"] for r in replies)
