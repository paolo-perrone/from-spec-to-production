"""Parser tests for the measurement script. They run offline on the Mac."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from measure import run as measure_run
from measure.run import (accept_refusals, accept_rule, bench_history, outside_ownership, parse_pytest_summary, screen,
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
    old = [{"p99_ms_uncached": p, "eval_pass_rate": 0.9, "cost_usd_per_request": 0.010, "error_rate": 0.0,
            "typical_words": 520, "with_code": 0.39} for p in (1000, 1100, 1050, 990, 1200)]
    faster = [{"p99_ms_uncached": p, "eval_pass_rate": 0.9, "cost_usd_per_request": 0.010, "error_rate": 0.0,
               "typical_words": 520, "with_code": 0.39} for p in (800, 850, 900, 820, 980)]
    overlap = [dict(r, p99_ms_uncached=p) for r, p in zip(faster, (800, 850, 900, 820, 995))]
    pricier = [dict(r, cost_usd_per_request=0.012) for r in faster]
    assert accept_rule(old, faster)["kept"] is True
    assert accept_rule(old, overlap)["kept"] is False
    assert accept_rule(old, pricier)["kept"] is False
    fails_faster = [dict(r, error_rate=0.05) for r in faster]  # a shorter timeout: slow requests became 502s
    assert accept_rule(old, fails_faster)["kept"] is False
    assert accept_rule(old, fails_faster)["error_guard_held"] is False
    shorter = [dict(r, typical_words=341) for r in faster]       # the trial's change: faster, and users lost a third
    fewer_with_code = [dict(r, with_code=0.25) for r in faster]
    assert accept_rule(old, shorter)["users_guard_held"] is False and accept_rule(old, shorter)["kept"] is False
    assert accept_rule(old, fewer_with_code)["kept"] is False
    with pytest.raises(ValueError):                                # a run from before Part 5 can't show what users got
        accept_rule([{k: v for k, v in r.items() if k != "with_code"} for r in old], faster)



def _bench_run(hour, **log):
    return {"log": {"time": f"2026-12-20T{hour:02d}:00:00Z", "workers": 5, "prompts_sha256": "p", "evals_sha256": "e",
                    **log},
            "prices": {"fast_input_per_m": 1.5, "fast_output_per_m": 7.5, "strong_input_per_m": 3.0,
                       "strong_output_per_m": 15.0},
            "result": {"requests": 200, "p99_ms_uncached": 1000.0, "eval_pass_rate": 1.0,
                       "cost_usd_per_request": 0.03, "error_rate": 0.0, "typical_words": 520, "with_code": 0.39}}


def test_accept_judges_alternating_runs_made_under_the_same_conditions():
    old = [(f"o{i}", _bench_run(2 * i)) for i in range(5)]
    new = [(f"n{i}", _bench_run(2 * i + 1)) for i in range(5)]
    assert accept_refusals(old, new) == []


def test_accept_refuses_a_run_made_under_other_conditions_and_runs_that_do_not_alternate():
    old = [(f"o{i}", _bench_run(2 * i)) for i in range(5)]
    new = [(f"n{i}", _bench_run(2 * i + 1)) for i in range(4)] + [("n4", _bench_run(9, workers=3))]
    assert any("n4 (new)" in r and "prompts at once" in r for r in accept_refusals(old, new))
    old_first = [(f"o{i}", _bench_run(i)) for i in range(5)]
    new_after = [(f"n{i}", _bench_run(5 + i)) for i in range(5)]
    assert any("do not alternate" in r for r in accept_refusals(old_first, new_after))
    no_time = [(name, dict(data, log={k: v for k, v in data["log"].items() if k != "time"})) for name, data in new]
    assert any("no time recorded" in r for r in accept_refusals(old, no_time))


def test_accept_on_the_command_line_stops_before_it_judges_mixed_runs(tmp_path, capsys):
    paths = {}
    for group, hours in (("old", (0, 2, 4, 6, 8)), ("new", (1, 3, 5, 7, 9))):
        paths[group] = []
        for h in hours:
            f = tmp_path / f"{group}-{h}.json"
            f.write_text(json.dumps(_bench_run(h, workers=1 if (group, h) == ("new", 9) else 5)))
            paths[group].append(str(f))
    with pytest.raises(SystemExit) as stop:
        measure_run.main(["accept", "--id", "x", "--dry-run", "--old", *paths["old"], "--new", *paths["new"]])
    assert "REFUSED" in str(stop.value) and "new-9.json" in str(stop.value)
    capsys.readouterr()
    Path(paths["new"][-1]).write_text(json.dumps(_bench_run(9)))
    measure_run.main(["accept", "--id", "x", "--dry-run", "--old", *paths["old"], "--new", *paths["new"]])
    assert "[dry run] would write" in capsys.readouterr().out


def test_a_stopped_screening_keeps_the_candidates_it_finished(tmp_path, monkeypatch):
    candidates = tmp_path / "candidates.jsonl"
    candidates.write_text('{"prompt": "capital of France", "must_contain": "paris"}\n'
                          '{"prompt": "capital of Italy", "must_contain": "rome"}\n')

    def post(url, prompt, quality, max_tokens):
        if "Italy" in prompt:
            raise KeyboardInterrupt  # the person stops the run on the second candidate
        return 200, {"model": quality, "fallback": False, "text": "Paris"}
    monkeypatch.setattr(measure_run, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(measure_run, "_post", post)
    args = ["screen-evals", "--id", "s", "--url", "http://x", "--candidates", str(candidates), "--runs", "2",
            "--cases-out", str(tmp_path / "cases.jsonl")]
    with pytest.raises(KeyboardInterrupt):
        measure_run.main(args)
    rows = [json.loads(x) for x in (tmp_path / "results" / "s.rows.jsonl").read_text().splitlines()]
    assert [(r["index"], r["fast_passes"], r["strong_passes"]) for r in rows] == [(0, 2, 2)]
    with pytest.raises(SystemExit) as stop:
        measure_run.main(args)  # the same --id again: refused before any request
    assert "never overwritten" in str(stop.value)


def test_the_screening_keeps_every_answer_so_it_can_be_graded_again():
    def post(url, prompt, quality, max_tokens):
        return 200, {"model": quality, "fallback": False, "text": f"{quality} {max_tokens}"}
    rows = screen("http://x", [{"prompt": "capital of France", "must_contain": "paris"}], 3, post)
    answers = rows[0]["answers"]
    assert [a["quality"] for a in answers] == ["fast"] * 3 + ["best"] * 3 + ["auto"]
    assert answers[0] == {"quality": "fast", "status": 200, "model": "fast", "fallback": False, "text": "fast 256",
                          "cached": False, "latency_ms": None, "cost_usd": None}


def test_a_candidate_both_models_always_fail_is_listed_as_suspect():
    screened = [
        {"prompt": "who made Git", "must_contain": "Linus Torvalds", "auto_to_strong": False, "fast_passes": 0,
         "strong_passes": 0},
        {"prompt": "easy", "must_contain": "c", "auto_to_strong": False, "fast_passes": 5, "strong_passes": 5},
        {"prompt": "lost", "must_contain": "d", "auto_to_strong": False, "fast_passes": 0, "strong_passes": 0,
         "stable": False},
    ]
    assert select_cases(screened, runs=5, hard=0, easy=1)["suspect"] == [
        {"prompt": "who made Git", "must_contain": "Linus Torvalds"}]


def test_the_recorded_screening_names_its_2_suspect_candidates():
    root = Path(__file__).resolve().parent.parent
    screened = json.loads((root / "results" / "build1-eval-screen-4.json").read_text())["result"]["screened"]
    suspect = [c["must_contain"] for c in select_cases(screened, runs=5)["suspect"]]
    assert suspect == ["Linus Torvalds", "Tim Berners-Lee"]


def test_hard_0_easy_20_picks_the_20_committed_eval_cases_from_the_recorded_screening():
    root = Path(__file__).resolve().parent.parent
    screened = json.loads((root / "results" / "build1-eval-screen-4.json").read_text())["result"]["screened"]
    committed = [json.loads(x) for x in (root / "evals" / "cases.jsonl").read_text().splitlines() if x.strip()]
    chosen = select_cases(screened, runs=5, hard=0, easy=20)
    assert chosen["short_by"] == 0 and chosen["cases"] == committed


def test_screen_evals_passes_hard_and_easy_to_the_pick(tmp_path, monkeypatch):
    candidates = tmp_path / "candidates.jsonl"
    candidates.write_text("".join(json.dumps({"prompt": f"q{i}", "must_contain": "a"}) + "\n" for i in range(3)))
    monkeypatch.setattr(measure_run, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(measure_run, "_post", lambda url, prompt, quality, max_tokens:
                        (200, {"model": quality, "fallback": False, "text": "a"}))
    cases = tmp_path / "cases.jsonl"
    measure_run.main(["screen-evals", "--id", "s", "--url", "http://x", "--candidates", str(candidates), "--runs", "1",
                      "--hard", "0", "--easy", "3", "--cases-out", str(cases)])
    assert [json.loads(x)["prompt"] for x in cases.read_text().splitlines()] == ["q0", "q1", "q2"]


def test_ownership_refuses_a_branch_that_is_not_there():
    r = subprocess.run([sys.executable, "-m", "measure.run", "ownership", "--id", "x", "--base", "part-2", "--head", "no-such-branch", "--owns", "a.py", "--dry-run"],
                       cwd=Path(__file__).resolve().parent.parent, capture_output=True, text=True)
    assert r.returncode == 1 and "there is no branch or commit no-such-branch here" in r.stderr
