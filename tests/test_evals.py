"""Part 3, evals agent: scoring answers (SPEC.md, section 5)."""
from gateway.evals import run_eval

CASES = [
    {"prompt": "What is the capital of France?", "must_contain": "Paris"},
    {"prompt": "What is 2 + 2?", "must_contain": "4"},
]


def test_run_eval_counts_the_passing_cases():
    answers = {CASES[0]["prompt"]: "The capital is Paris.", CASES[1]["prompt"]: "five"}
    result = run_eval(CASES, lambda prompt, quality: answers[prompt])
    assert result == {"cases": 2, "passed": 1, "pass_rate": 0.5}


def test_run_eval_ignores_case():
    result = run_eval(CASES[:1], lambda prompt, quality: "PARIS")
    assert result["passed"] == 1


def test_run_eval_requests_auto_quality():
    seen = []

    def generate(prompt, quality):
        seen.append((prompt, quality))
        return "Paris"

    run_eval(CASES[:1], generate)
    assert seen == [(CASES[0]["prompt"], "auto")]


def test_run_eval_ignores_case_for_substrings():
    cases = [
        {"prompt": "p1", "must_contain": "paris"},
        {"prompt": "p2", "must_contain": "LYON"},
    ]
    answers = {"p1": "The capital is PARIS.", "p2": "try lyon instead"}
    result = run_eval(cases, lambda prompt, quality: answers[prompt])
    assert result == {"cases": 2, "passed": 2, "pass_rate": 1.0}


def test_run_eval_treats_none_answer_as_failure():
    result = run_eval(CASES[:1], lambda prompt, quality: None)
    assert result == {"cases": 1, "passed": 0, "pass_rate": 0.0}


def test_run_eval_accumulates_passes_after_a_failure():
    cases = [
        {"prompt": "p1", "must_contain": "a"},
        {"prompt": "p2", "must_contain": "b"},
        {"prompt": "p3", "must_contain": "c"},
    ]
    answers = {"p1": "nope", "p2": "has b", "p3": "has c"}
    result = run_eval(cases, lambda prompt, quality: answers[prompt])
    assert result["cases"] == 3
    assert result["passed"] == 2


def test_run_eval_computes_unrounded_pass_rate_over_total_cases():
    cases = [
        {"prompt": "p1", "must_contain": "a"},
        {"prompt": "p2", "must_contain": "b"},
        {"prompt": "p3", "must_contain": "c"},
    ]
    answers = {"p1": "a", "p2": "nope", "p3": "nope"}
    result = run_eval(cases, lambda prompt, quality: answers[prompt])
    assert result == {"cases": 3, "passed": 1, "pass_rate": 1 / 3}


def test_run_eval_accepts_a_generator_of_cases():
    cases = (c for c in CASES)
    answers = {CASES[0]["prompt"]: "Paris", CASES[1]["prompt"]: "4"}
    result = run_eval(cases, lambda prompt, quality: answers[prompt])
    assert result == {"cases": 2, "passed": 2, "pass_rate": 1.0}


def test_run_eval_handles_empty_cases():
    result = run_eval([], lambda prompt, quality: "anything")
    assert result == {"cases": 0, "passed": 0, "pass_rate": 0.0}
