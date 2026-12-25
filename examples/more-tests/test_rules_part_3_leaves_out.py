"""8 rules of SPEC.md, sections 2, 3 and 5, that Part 3's 73 tests don't check and its agents' 52 breaks leave out.

Copy this file into your own copy's tests/, read it, and commit it yourself, as with the files beside it.
"""
from conftest import FAST, generate
from gateway.cache import Cache
from gateway.evals import run_eval


def test_the_token_estimate_counts_characters_and_not_bytes(client):
    assert generate(client, "é" * 8000, quality="auto").json()["model"] == FAST


def test_two_long_prompts_that_differ_at_the_end_are_2_entries(client, backend):
    generate(client, "a" * 1500 + "1")
    assert generate(client, "a" * 1500 + "2").json()["cached"] is False
    assert len(backend.calls) == 2


def test_two_spaces_and_one_space_are_2_prompts(client):
    generate(client, "a  b")
    assert generate(client, "a b").json()["cached"] is False


def test_characters_that_look_alike_are_2_prompts(client):
    generate(client, "x²")
    assert generate(client, "x2").json()["cached"] is False


def test_an_entry_is_a_miss_at_its_time_limit(clock):
    cache = Cache(ttl_seconds=60, clock=clock)
    cache.put("key", "text")
    clock.advance(60)
    assert cache.get("key") is None


def test_the_expected_text_counts_at_the_end_of_a_long_answer():
    assert run_eval([{"prompt": "p", "must_contain": "end"}], lambda prompt, quality: "x " * 200 + "end")["passed"] == 1


def test_the_expected_text_keeps_its_punctuation():
    assert run_eval([{"prompt": "p", "must_contain": "99.9"}], lambda prompt, quality: "It is 99.9 percent.")["passed"] == 1


def test_a_case_sends_its_prompt_as_written():
    sent = []
    run_eval([{"prompt": " p\n", "must_contain": "x"}], lambda prompt, quality: sent.append(prompt) or "x")
    assert sent == [" p\n"]
