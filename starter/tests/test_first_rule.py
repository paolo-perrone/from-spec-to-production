"""The 2 cache lines of SPEC.md as tests that fail until the code exists. Swap them for your own first rule."""
import pytest


class FakeModel:
    """Stands in for the model API: it answers every call with one fixed reply, and counts the calls."""

    def __init__(self, cut_off=False, fails=False):
        self.calls = 0
        self.cut_off = cut_off
        self.fails = fails

    def __call__(self, prompt):
        self.calls += 1
        if self.fails:
            raise ConnectionError("no answer")
        return {"text": "a fixed reply", "cut_off": self.cut_off}


def ask(prompt, model):
    from service import ask  # your code, which doesn't exist yet

    return ask(prompt, model)


def test_a_hit_says_so_costs_nothing_and_calls_no_model():
    model = FakeModel()
    ask("a question asked twice", model)
    second = ask("a question asked twice", model)
    assert second["cached"] is True
    assert second["cost_usd"] == 0
    assert model.calls == 1


def test_a_failed_request_is_never_cached():
    model = FakeModel(fails=True)
    with pytest.raises(ConnectionError):
        ask("a question that fails first", model)
    model.fails = False
    assert ask("a question that fails first", model)["cached"] is False


def test_an_answer_cut_off_at_the_cap_is_never_cached():
    model = FakeModel(cut_off=True)
    ask("a question with a long answer", model)
    assert ask("a question with a long answer", model)["cached"] is False
    assert model.calls == 2
