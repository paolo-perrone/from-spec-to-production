"""A fake model backend and a fake clock, so every test runs offline, with no API key, in milliseconds."""
import asyncio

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
        self.reasons = []        # the BackendError message of each next call, plain or streamed, in order; None lets that call answer
        self.blocked = set()     # models that decline the prompt (BlockedError)
        self.finish_reason = "STOP"
        self.latency_s = {}      # model -> seconds each call takes
        self.replies = {}        # prompt -> answer text
        self.tokens = (100, 50)  # (input, output) tokens every call reports
        self.stream_calls = []   # (model, prompt, max_tokens) per streamed call
        self.pieces = {}         # prompt -> the answer as the pieces a stream sends
        self.first_piece_s = {}  # model -> seconds a streamed call takes to its first piece
        self.fail_after = {}     # model -> pieces a streamed call sends before it raises BackendError
        self.block_after = {}    # model -> pieces a streamed call sends before the model declines (BlockedError)
        self.first_left = None   # a threading.Event: the second piece waits until the first one has left the gateway
        self.on_event_loop = False  # True once a piece after the first was read on the server's event loop

    def _fail_if_told(self, model):
        if self.reasons:
            reason = self.reasons.pop(0)
            if reason:
                raise BackendError(reason)
        if model in self.failing:
            raise BackendError(f"{model} unavailable")
        if model in self.blocked:
            raise BlockedError("SAFETY")

    def _note_the_event_loop(self):
        try:
            asyncio.get_running_loop()
            self.on_event_loop = True
        except RuntimeError:  # no loop in this thread, as it should be
            pass

    def generate_stream(self, model, prompt, max_tokens):
        """The answer piece by piece, then one Completion that holds the whole answer and the token counts."""
        self.stream_calls.append((model, prompt, max_tokens))
        first = self.first_piece_s.get(model, 0.02)
        self.clock.advance(first)
        self._fail_if_told(model)
        pieces = self.pieces.get(prompt, [self.replies.get(prompt, f"answer from {model}")])
        for sent, piece in enumerate(pieces):
            if self.fail_after.get(model) == sent:
                raise BackendError(f"{model} interrupted")
            if self.block_after.get(model) == sent:
                raise BlockedError("RECITATION")
            if sent == 1 and self.first_left is not None and not self.first_left.wait(5):
                raise BackendError("the first piece had not left the gateway")
            yield piece
            self._note_the_event_loop()
        self.clock.advance(max(0.0, self.latency_s.get(model, 0.05) - first))
        yield Completion(text="".join(pieces), input_tokens=self.tokens[0], output_tokens=self.tokens[1],
                         finish_reason=self.finish_reason)

    def generate(self, model, prompt, max_tokens):
        self.calls.append((model, prompt, max_tokens))
        self.clock.advance(self.latency_s.get(model, 0.05))
        self._fail_if_told(model)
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
