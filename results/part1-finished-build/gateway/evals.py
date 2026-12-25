"""The eval runner (SPEC.md, section 5)."""


def run_eval(cases, generate):
    total = len(cases)
    passed = 0
    for case in cases:
        answer = generate(case["prompt"], "auto")
        if case["must_contain"].lower() in answer.lower():
            passed += 1
    return {
        "cases": total,
        "passed": passed,
        "pass_rate": passed / total if total else 0.0,
    }
