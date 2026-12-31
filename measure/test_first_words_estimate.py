"""Offline tests of measure/first_words_estimate.py. Every expected value was worked out by hand."""
import json
import re
from pathlib import Path

import pytest

from measure import first_words_estimate as fwe

ROOT = Path(__file__).resolve().parent.parent
H, N = fwe.HYDROGEN, fwe.NEON
LOW = [str(ROOT / "results" / f"part5-trial-{name}-low-answers.jsonl") for name in ("hydrogen", "both")]
NO_STALL = {H: 0.0, N: 0.0}


def test_the_first_words_come_after_the_thinkings_share_of_the_time():
    # 400 characters in and 400 out at 4 a token: 100 tokens in ($0.00015) and 100 of answer. The bill holds 400 tokens
    # out ($0.003), so 300 were thinking: three quarters of 20 seconds.
    row = {"model": H, "cost_usd": 0.00315, "prompt_chars": 400, "answer_chars": 400}
    assert fwe.first_words(row, 20.0, 4.0) == pytest.approx(15.0)


def test_an_answer_longer_than_its_bill_starts_at_once_and_never_before():
    row = {"model": H, "cost_usd": 0.00315, "prompt_chars": 400, "answer_chars": 40000}
    assert fwe.first_words(row, 20.0, 4.0) == 0.0


def test_today_only_the_stalled_and_the_slow_are_late():
    # Hydrogen: half its answers at 5 s, half at 40. It stalls 1 time in 5, Neon never: 0.8 / 2 + 0.2 = 0.6 late.
    assert fwe.play([5.0, 40.0], [10.0], {H: 0.2, N: 0.0}, None, "today", None) == pytest.approx((0.6, 1.0, 0.0))


def test_handing_over_is_late_when_the_wait_and_neon_together_pass_30():
    # at a 15 s limit the 40 s half is dropped. Neon at 10 s answers at 25, Neon at 20 s at 35.
    assert fwe.play([5.0, 40.0], [10.0], NO_STALL, None, "neon", 15) == pytest.approx((0.0, 1.0, 0.5))
    assert fwe.play([5.0, 40.0], [20.0], NO_STALL, None, "neon", 15) == pytest.approx((0.5, 1.0, 0.5))


def test_a_dropped_call_whose_next_one_stalls_is_lost_and_a_kept_one_is_not():
    alone = {H: 0.5, N: 0.5}
    # half the first calls stall and half take 20 s. At 15 s all of them get a second call.
    late, answered, early = fwe.play([20.0], [1.0], alone, None, "again", 15)
    assert (answered, early) == pytest.approx((0.5, 1.0))
    late, answered, early = fwe.play([20.0], [1.0], alone, None, "beside", 15)
    assert (late, answered, early) == pytest.approx((0.25, 0.75, 1.0))  # the 20 s answer comes; after a stall, 35 s


def test_after_a_stall_the_logs_own_rate_is_used_when_it_is_given():
    assert fwe.play([5.0], [1.0], {H: 0.5, N: 0.0}, 0.4, "today", None) == pytest.approx((0.3, 0.8, 0.0))


def command(capsys, *more):
    logs = [str(ROOT / "results" / f"part5-old-{i}-log.jsonl") for i in (1, 2, 3)]
    fwe.main([*logs, "--sizes", str(ROOT / "results" / "part5-old-answer-sizes.jsonl"), *more])
    return capsys.readouterr().out


def test_the_saved_estimate_is_what_the_command_prints_today(capsys):
    saved = (ROOT / "results" / "part8-first-words-estimate.txt").read_text()
    said = command(capsys, "--low", *LOW)
    assert said.startswith("AN ESTIMATE") and saved.endswith(said)


def new_run(tmp_path, short_s=4.0, long_s=20.0):
    """A streamed run of the benchmark's 200 prompts: the path of its result file."""
    prompts = [json.loads(line)["prompt"] for line in (ROOT / "bench" / "prompts.jsonl").read_text().splitlines()]
    row = lambda i, **more: {"kind": "prompt", "index": i, "status": 200, "error": None, "fallback": False, "model": H,
                             "first_wall_ms": 1000 * (long_s if len(prompts[i]) > 8000 else short_s), **more}
    rows = [row(i) for i in range(200)]
    rows[0].update(fallback=True, first_wall_ms=99000.0)
    path = tmp_path / "new.json"
    path.write_text(json.dumps({"rows": rows}))
    return ["--measured", str(path), "--prompts", str(ROOT / "bench" / "prompts.jsonl")]


def late(said, way, limit):
    """The line's 2 columns: late answers and second calls, each as (lowest, highest)."""
    line = next(one for one in said.splitlines() if one.split()[:3] == [way, str(limit), "s"])
    columns = [[float(v) for v in part.split(" to ")] for part in re.split(r"\s{2,}", line.split(f"{limit} s", 1)[1].strip())]
    return tuple((c[0], c[-1]) for c in columns)


def test_a_measured_run_takes_the_place_of_hydrogens_estimate_and_of_nothing_else(tmp_path, capsys):
    said = command(capsys, *new_run(tmp_path), "--stalled", "0", "199")
    assert "Hydrogen's first words are measured, and its stalled calls counted in the same run" in said
    assert "Hydrogen on long  questions,  40 answers: typical first words 20 s" in said
    assert "inside 10 s 80 in 100, after 30 s 0 in 100" in said
    assert "Neon     on short questions,  23 answers" in said


def test_a_quick_run_with_no_stall_has_no_late_answer_and_needs_no_limit(tmp_path, capsys):
    """The fault of 2026-12-25: this run was given the old logs' 11 stalls in 100, and printed 6.8 to 9.7 late."""
    said = command(capsys, *new_run(tmp_path, 4.0, 4.0), "--stalled", "0", "200")
    assert "0 of 200 first calls to Hydrogen ran out of time" in said and "Hydrogen 11%" not in said
    assert late(said, "today", 90) == ((0.0, 0.0), (0.0, 0.0))
    assert late(said, "beside", 10) == ((0.0, 0.0), (0.0, 0.0))


def test_the_runs_own_stalls_make_its_late_answers(tmp_path, capsys):
    # every answer at 4 s and 10 of 200 first calls stalled, 5 in 100. With no limit Neon is asked after 90 s and is late.
    # Neon stalls 22 times in 150 on its own: 5 * 128/150 late of 95 + that. Tied, 33 times in 79: 5 * 46/79 of 95 + that.
    alone, tied = 5 * 128 / 150, 5 * 46 / 79
    said = command(capsys, *new_run(tmp_path, 4.0, 4.0), "--stalled", "10", "200")
    assert "10 of 200 first calls" in said
    assert late(said, "today", 90)[0] == pytest.approx((100 * tied / (95 + tied), 100 * alone / (95 + alone)), abs=0.05)
    # asked again after 10 s, Hydrogen answers at 14 s: none is late, and 5 in 100 get a second call
    assert late(said, "beside", 10) == ((0.0, 0.0), (5.0, 5.0))


@pytest.mark.parametrize("more, why", [
    ([], "go together"), (["--stalled", "5", "4"], "K from 0 to N"), (["--stalled", "0", "0"], "N 1 or more"),
    (["--stalled", "-1", "9"], "K from 0 to N"), (["--stalled", "0", "9", "--low", *LOW], "give one of them")])
def test_a_measured_run_without_its_own_count_is_refused(tmp_path, capsys, more, why):
    with pytest.raises(SystemExit) as stop:
        command(capsys, *new_run(tmp_path), *more)
    said = capsys.readouterr()
    assert stop.value.code == 2 and why in said.err and not said.out


def test_a_count_with_no_measured_run_is_refused(capsys):
    with pytest.raises(SystemExit):
        command(capsys, "--stalled", "0", "9")
    assert "go together" in capsys.readouterr().err


def test_a_log_given_twice_is_refused():
    log = str(ROOT / "results" / "part5-old-1-log.jsonl")
    with pytest.raises(SystemExit, match="twice"):
        fwe.main([log, log, "--sizes", str(ROOT / "results" / "part5-old-answer-sizes.jsonl")])


def test_the_logs_and_the_sizes_hold_no_text():
    for path in sorted((ROOT / "results").glob("part5-old-?-log.jsonl")):
        for line in path.read_text().splitlines():
            assert set(json.loads(line)) == {"request_id", "model", "cached", "fallback", "truncated", "status", "latency_ms",
                                             "cost_usd", "severity", "errors", "model_version"}
    for line in (ROOT / "results" / "part5-old-answer-sizes.jsonl").read_text().splitlines():
        one = json.loads(line)
        assert set(one) == {"request_id", "prompt", "prompt_chars", "answer_chars"}
        assert all(isinstance(one[k], int) or one[k] is None for k in ("prompt", "prompt_chars", "answer_chars"))


def test_a_stall_makes_a_late_answer_or_a_lost_one():
    # every answer at 5 s, 1 call in 10 stalls, and half of those get no answer after it: 0.9 + 0.05 come, 0.05 late
    assert fwe.lines_at([5.0], [5.0], 0.1, 0.5) == pytest.approx((100 * 0.9 / 0.95, 100 * 0.05 / 0.95))


def test_the_short_and_the_long_questions_count_4_to_1():
    assert fwe.lines_at([5.0], [40.0], 0.0, 0.0) == pytest.approx((80.0, 20.0))


def test_the_low_answers_are_hydrogens_16_short_ones_twice():
    low = fwe.low_answers(LOW)
    assert len(low) == 32 and all(r["model"] == H and r["prompt_chars"] <= 8000 for r in low)


def test_the_raw_runs_hold_the_repos_own_questions_and_no_path_of_ours():
    public = {json.loads(line)["prompt"] for name in ("bench/trial-prompts.jsonl", "evals/trial-cases.jsonl")
              for line in (ROOT / name).read_text().splitlines()}
    files = sorted((ROOT / "results").glob("part5-trial-*"))
    assert len(files) == 9
    for path in files:
        text = path.read_text()
        assert "/Users/" not in text and "AIza" not in text and "ya29." not in text and "PRIVATE KEY" not in text
        if path.name.endswith("-answers.jsonl"):
            assert all(json.loads(line)["request"]["prompt"] in public for line in text.splitlines())
