"""3 bad moments kept as tests, so they are checked at every change: python -m pytest examples/test_a_bad_moment.py

The stand-in answers where the model is, and keeps its own list of the calls it got. Each test sets a plan on it, asks the service, and reads 3
things: the answer, the log and the running total. To use it on your service, copy this file and ten-builds/judge/stand_in.py into your tests, put
your service in place of Service, and your models' names and prices in PRICE. For OpenAI's chat completions copy stand_in_openai.py too, and take StandIn from it.

See the first test fail before you trust it: put `if True:` in place of the condition on finish_reason. Don't delete the line: the ones under
it are indented, so Python would stop before any test runs. docs/six-bad-moments.md has it as one command, with what it prints.
"""
import json
import sys
from pathlib import Path

import pytest
from google import genai

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ten-builds" / "judge"))  # not needed once stand_in.py is beside this file
import stand_in  # noqa: E402

QUESTION, HALF, WHOLE = "How do I rotate a key?", "First, open the", "First, open the console."
PRICE = {"first-model": (1.0, 2.0), "second-model": (10.0, 20.0)}  # dollars per million tokens, in and out


class Answer(str):
    """The text, and whether it is cut: not whole, so the person who asked has to be told."""
    cut = True


class Service:
    """A made-up service: a cache, a second model for when the first fails, a log line a request, and a running total."""

    def __init__(self, url, log):
        self.client = genai.Client(vertexai=False, api_key="none", http_options={"base_url": url})
        self.log, self.kept, self.total = log, {}, 0.0

    def ask(self, question):
        answer, cost = self.kept.get(question), 0.0
        for model in PRICE if answer is None else ():
            try:
                got = self.client.models.generate_content(model=model, contents=question)
            except genai.errors.APIError:
                continue
            answer = Answer(got.text or "")
            if got.candidates:  # none when the model blocked the prompt, and Google bills nothing for that
                cost = self.price(model, got.usage_metadata)
            if got.candidates and got.candidates[0].finish_reason == "STOP":  # it ended by itself
                answer.cut = False
                self.kept[question] = answer
            break
        self.total += cost
        with self.log.open("a") as f:
            f.write(json.dumps({"cost_usd": cost}) + "\n")
        return answer

    def price(self, model, used):
        """A count the model leaves out is None, so read it as 0. Gemini bills the tokens it thinks with as output."""
        tokens_out = (used.candidates_token_count or 0) + (used.thoughts_token_count or 0)
        return ((used.prompt_token_count or 0) * PRICE[model][0] + tokens_out * PRICE[model][1]) / 1e6


@pytest.fixture
def model(monkeypatch):
    monkeypatch.setattr(stand_in, "PRICE", PRICE)
    s = stand_in.StandIn()
    yield s
    s.server.shutdown()


@pytest.fixture
def service(model, tmp_path):
    return Service(model.url, tmp_path / "log.jsonl")


def every_call_is_counted(service, model):
    """The calls the stand-in got, held against the 2 places where the service writes a cost."""
    paid = sum(call["cost"] for call in model.calls)
    logged = sum(json.loads(line)["cost_usd"] for line in service.log.read_text().splitlines())
    assert model.unknown == []  # a call the stand-in turned away is no pass
    assert logged == pytest.approx(paid) and service.total == pytest.approx(paid)


# seconds to wait, what the model does, what it says
def stops_halfway_once(name, nth):
    if nth == 1:
        return 0, "cut", "First, open the"
    return 0, "answers", "First, open the console."


def test_an_answer_cut_off_is_never_given_to_the_next_person(service, model):
    model.plans[QUESTION] = stops_halfway_once
    first = service.ask(QUESTION)  # the first person gets the half
    assert service.ask(QUESTION) == "First, open the console."
    assert len(model.calls) == 2  # the stand-in's own list
    assert first == HALF and first.cut  # and is told that it is cut
    assert not service.ask(QUESTION).cut
    every_call_is_counted(service, model)


def test_the_second_models_answer_is_paid_for_once(service, model):
    model.plans[QUESTION] = lambda name, nth: (0, "fails", "") if name == "first-model" else (0, "answers", WHOLE)
    assert [service.ask(QUESTION) for _ in range(3)] == [WHOLE] * 3
    assert [call["how"] for call in model.calls].count("answers") == 1
    every_call_is_counted(service, model)


def test_a_blocked_prompt_leaves_its_log_line_and_is_never_kept(service, model):
    model.plans[QUESTION] = lambda name, nth: (0, "blocks", "") if nth == 1 else (0, "answers", WHOLE)
    first = service.ask(QUESTION)
    assert first == "" and first.cut and len(service.log.read_text().splitlines()) == 1
    assert service.ask(QUESTION) == WHOLE
    every_call_is_counted(service, model)
