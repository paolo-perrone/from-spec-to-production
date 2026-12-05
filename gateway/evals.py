"""The eval runner (SPEC.md, section 5)."""


def run_eval(cases, generate):
    """Run eval cases with ``auto`` quality and return case count, passes, and pass rate."""
    case_list = list(cases)
    passed = 0
    for case in case_list:
        answer = generate(case["prompt"], "auto")
        if case["must_contain"].lower() in (answer or "").lower():
            passed += 1
    total = len(case_list)
    return {
        "cases": total,
        "passed": passed,
        "pass_rate": passed / total if total else 0.0,
    }
