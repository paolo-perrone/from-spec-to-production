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
