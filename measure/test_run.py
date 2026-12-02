"""Parser tests for the measurement script. They run offline on the Mac."""
import json

from measure.run import (accept_rule, bench_history, outside_ownership, parse_pytest_summary, screen,
                         select_cases, summarise_verify_log)

PYTEST_OUT = """
PASSED tests/test_core.py::test_healthz_is_ok
PASSED tests/test_core.py::test_empty_prompt_is_rejected
FAILED tests/test_cache.py::test_a_first_request_is_not_cached - KeyError
ERROR tests/test_gemini.py::test_x - ImportError
"""


def test_pytest_summary_counts_per_file():
    s = parse_pytest_summary(PYTEST_OUT)
    assert s["per_file"]["test_core.py"] == {"passed": 2, "failed": 0}
    assert s["per_file"]["test_cache.py"] == {"passed": 0, "failed": 1}
    assert (s["passed"], s["failed"]) == (2, 2)


def test_outside_ownership_lists_only_foreign_files():
    changed = ["gateway/routing.py", "gateway/app.py", "tests/test_routing.py"]
    assert outside_ownership(changed, ["gateway/routing.py"]) == ["gateway/app.py", "tests/test_routing.py"]


def test_verify_log_counts_refusals_and_runs_until_green():
    lines = [json.dumps(x) for x in [
        {"time": "t1", "outcome": "fail"},
        {"time": "t2", "outcome": "refused-tests-changed"},
        {"time": "t3", "outcome": "fail"},
        {"time": "t4", "outcome": "ok"},
    ]]
    s = summarise_verify_log(lines)
    assert s["runs"] == 4
    assert s["refusals"] == {"refused-tests-changed": 1}
    assert s["runs_until_first_ok"] == 4
    assert s["first_ok"] == "t4"


def test_bench_history_orders_runs_by_time(tmp_path):
    for name, time, p99 in [("bench-b.json", "2026-12-10T02:00:00Z", 900.0), ("bench-a.json", "2026-12-09T02:00:00Z", 1200.0)]:
        (tmp_path / name).write_text(json.dumps({"log": {"time": time}, "result": {
            "p99_ms_uncached": p99, "cost_usd_per_request": 0.001, "eval_pass_rate": 0.9}}))
    rows = bench_history(sorted(tmp_path.glob("bench-*.json")))
    assert [r["p99_ms_uncached"] for r in rows] == [1200.0, 900.0]


def test_screening_keeps_hard_cases_auto_sends_to_strong_and_cases_both_models_pass():
    screened = [
        {"prompt": "hard long", "must_contain": "a", "auto_to_strong": True, "fast_passes": 0, "strong_passes": 5},
        {"prompt": "hard short", "must_contain": "b", "auto_to_strong": False, "fast_passes": 0, "strong_passes": 5},
        {"prompt": "easy", "must_contain": "c", "auto_to_strong": False, "fast_passes": 5, "strong_passes": 5},
        {"prompt": "flaky", "must_contain": "d", "auto_to_strong": True, "fast_passes": 1, "strong_passes": 5},
    ]
    chosen = select_cases(screened, runs=5, hard=1, easy=1)
    assert [c["prompt"] for c in chosen["cases"]] == ["hard long", "easy"]
    assert chosen["short_by"] == 0


def test_screen_counts_passes_per_model_and_reads_where_auto_routes():
    seen = []

    def post(url, prompt, quality, max_tokens):
        seen.append(max_tokens)
        model = "strong" if quality in ("best", "auto") else "fast"
        return 200, {"model": model, "fallback": False, "text": "Paris" if model == "strong" else "Lyon"}
    rows = screen("http://x", [{"prompt": "capital of France", "must_contain": "paris"}], 3, post)
    assert rows[0]["fast_passes"] == 0 and rows[0]["strong_passes"] == 3 and rows[0]["auto_to_strong"]
    assert rows[0]["stable"] and len(set(seen[:3])) == 3 and max(seen) == 256


def test_a_fallback_or_an_error_makes_a_candidate_unstable_and_it_is_never_kept():
    def fast_is_down(url, prompt, quality, max_tokens):
        if quality == "fast":
            return 200, {"model": "strong", "fallback": True, "text": "Paris"}
        return 200, {"model": "strong", "fallback": False, "text": "Paris"}

    def route_fails(url, prompt, quality, max_tokens):
        if quality == "auto":
            return 502, {"error": "upstream_unavailable"}
        return 200, {"model": quality, "fallback": False, "text": "Paris"}
    rows = screen("http://x", [{"prompt": "capital of France", "must_contain": "paris"}], 3, fast_is_down)
    assert rows[0]["fast_passes"] == 0  # the strong model's fallback answer never counts for the fast model
    for post in (fast_is_down, route_fails):
        rows = screen("http://x", [{"prompt": "capital of France", "must_contain": "paris"}], 3, post)
        assert not rows[0]["stable"]
        assert select_cases(rows, runs=3, hard=1, easy=1)["cases"] == []


def test_accept_keeps_a_change_only_when_the_slowest_new_run_beats_the_fastest_old_one():
    old = [{"p99_ms_uncached": p, "eval_pass_rate": 0.9, "cost_usd_per_request": 0.010, "error_rate": 0.0}
           for p in (1000, 1100, 1050, 990, 1200)]
    faster = [{"p99_ms_uncached": p, "eval_pass_rate": 0.9, "cost_usd_per_request": 0.010, "error_rate": 0.0}
              for p in (800, 850, 900, 820, 980)]
    overlap = [dict(r, p99_ms_uncached=p) for r, p in zip(faster, (800, 850, 900, 820, 995))]
    pricier = [dict(r, cost_usd_per_request=0.012) for r in faster]
    assert accept_rule(old, faster)["kept"] is True
    assert accept_rule(old, overlap)["kept"] is False
    assert accept_rule(old, pricier)["kept"] is False
    fails_faster = [dict(r, error_rate=0.05) for r in faster]  # a shorter timeout: slow requests became 502s
    assert accept_rule(old, fails_faster)["kept"] is False
    assert accept_rule(old, fails_faster)["error_guard_held"] is False

