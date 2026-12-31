"""The first model is slow, a second is asked too, and both calls have to be in the total and in the log line: python -m pytest examples/test_slow_first_model.py

The stand-in answers where the models are, and takes 2 seconds on the first. The service asks the second after half a second and hands out its answer. The slow
call runs on, and you pay for it too.

To use it on your service, copy this file and ten-builds/judge/stand_in.py into your tests, put your service in place of Service, and your models' names and
prices in PRICE, the one it asks first in front. SLOW has to be longer than your service waits before it asks the second. For OpenAI's chat completions copy
stand_in_openai.py too, and take StandIn from it. A model that fails or blocks the prompt is in test_a_bad_moment.py.

See it fail before you trust it: put `self.write, done` in place of `self.write, started`. Only the call that answered is counted then.
"""
import json
import sys
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

import pytest
from google import genai

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ten-builds" / "judge"))  # not needed once stand_in.py is beside this file
import stand_in  # noqa: E402

QUESTION, WHOLE = "How do I rotate a key?", "First, open the console."
PRICE = {"first-model": (1.0, 2.0), "second-model": (10.0, 20.0)}  # dollars per million tokens, in and out
SLOW = 2  # seconds the first model takes


class Service:
    """A made-up service: it asks a second model when the first is slow, and hands out the answer that comes first."""

    def __init__(self, url, log, patience=0.5):
        self.client = genai.Client(vertexai=False, api_key="none", http_options={"base_url": url})
        self.log, self.patience, self.total, self.pool = log, patience, 0.0, ThreadPoolExecutor()

    def ask(self, question):
        first, second = PRICE
        started = [self.pool.submit(self.call, first, question)]
        done, _ = wait(started, timeout=self.patience)
        if not done:
            started.append(self.pool.submit(self.call, second, question))
            done, _ = wait(started, return_when=FIRST_COMPLETED)
        self.pool.submit(self.write, started)  # the slow call is still open, so the line is written after the answer is out
        return next(iter(done)).result()[0]

    def call(self, model, question):
        """The answer and its cost. Gemini bills the tokens it thinks with as output, and a count it leaves out is None."""
        got = self.client.models.generate_content(model=model, contents=question)
        used = got.usage_metadata
        tokens_out = (used.candidates_token_count or 0) + (used.thoughts_token_count or 0)
        return got.text, ((used.prompt_token_count or 0) * PRICE[model][0] + tokens_out * PRICE[model][1]) / 1e6

    def write(self, started):
        cost = sum(call.result()[1] for call in started)  # every call it started, once each has ended
        self.total += cost
        with self.log.open("a") as f:
            f.write(json.dumps({"cost_usd": cost}) + "\n")


@pytest.fixture
def model(monkeypatch):
    monkeypatch.setattr(stand_in, "PRICE", PRICE)
    s = stand_in.StandIn()
    s.plans[QUESTION] = lambda name, nth: (SLOW if name == "first-model" else 0, "answers", WHOLE)
    yield s
    s.server.shutdown()


def test_both_calls_are_in_the_total_and_in_the_log_line_when_the_first_model_is_slow(model, tmp_path):
    service, start = Service(model.url, tmp_path / "log.jsonl"), time.monotonic()
    assert service.ask(QUESTION) == WHOLE
    assert time.monotonic() - start < SLOW  # the second model's answer: nobody waited for the slow one
    model.quiet(0.5)  # until no call is open, and half a second more for the line
    first, second = model.calls
    assert first["ended"] > second["began"] and first["state"] == second["state"] == "ran to its end"  # both were open at once, so the moment happened
    assert model.unknown == []  # a call the stand-in turned away is no pass
    paid = first["cost"] + second["cost"]
    assert [json.loads(line)["cost_usd"] for line in service.log.read_text().splitlines()] == [pytest.approx(paid)]
    assert service.total == pytest.approx(paid)
