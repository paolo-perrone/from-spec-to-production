"""A fake model backend and a fake clock, so every test runs offline, with no API key, in milliseconds."""
import pytest
from fastapi.testclient import TestClient

from gateway.app import create_app
from gateway.backends import BackendError, BlockedError, Completion
from gateway.config import GatewayConfig, ModelPrice

FAST = "fast-model"
STRONG = "strong-model"


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class FakeBackend:
    """Answers with canned text, records every call, and can be told to fail or to take time."""

    def __init__(self, clock):
        self.clock = clock
        self.calls = []          # (model, prompt, max_tokens) per call
        self.failing = set()     # models that raise BackendError
        self.reasons = []        # the BackendError message of each next call, in order; None lets that call answer
        self.blocked = set()     # models that decline the prompt (BlockedError)
        self.finish_reason = "STOP"
        self.latency_s = {}      # model -> seconds each call takes
        self.replies = {}        # prompt -> answer text
        self.tokens = (100, 50)  # (input, output) tokens every call reports

    def generate(self, model, prompt, max_tokens):
        self.calls.append((model, prompt, max_tokens))
        self.clock.advance(self.latency_s.get(model, 0.05))
        if self.reasons:
            reason = self.reasons.pop(0)
            if reason:
                raise BackendError(reason)
        if model in self.failing:
            raise BackendError(f"{model} unavailable")
        if model in self.blocked:
            raise BlockedError("SAFETY")
        text = self.replies.get(prompt, f"answer from {model}")
        return Completion(text=text, input_tokens=self.tokens[0], output_tokens=self.tokens[1],
                          finish_reason=self.finish_reason)


@pytest.fixture
def config():
    return GatewayConfig(
        fast_model=FAST,
        strong_model=STRONG,
        prices={
            FAST: ModelPrice(input_per_m=1.0, output_per_m=2.0),
            STRONG: ModelPrice(input_per_m=10.0, output_per_m=20.0),
        },
        auto_strong_above_tokens=2000,
        cache_ttl_seconds=3600,
    )


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def backend(clock):
    return FakeBackend(clock)


@pytest.fixture
def client(backend, config, clock):
    return TestClient(create_app(backend=backend, config=config, clock=clock))


def generate(client, prompt="hello", **body):
    return client.post("/v1/generate", json={"prompt": prompt, **body})
