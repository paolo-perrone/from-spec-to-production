"""Offline tests for the morning read (Part 5): the benchmark's --answers file, its client clock on an empty answer,
and python -m measure.side_by_side. No gateway, no model call."""
import json
import time

import pytest

from gateway import bench
from measure import side_by_side

PRICES = ["--fast-price-in", "1.5", "--fast-price-out", "7.5", "--strong-price-in", "3", "--strong-price-out", "15"]


def answers_of(tmp_path, monkeypatch, reply, *more):
    """Run the benchmark's command line on 3 prompts with `reply(prompt) -> (status, body)`; return its result and answers."""
    monkeypatch.setattr(bench, "_make_post", lambda url, client: lambda body: reply(body["prompt"]))
    monkeypatch.setattr(bench, "_unreachable", lambda url: None)
    prompts, cases = tmp_path / "p.jsonl", tmp_path / "c.jsonl"
    prompts.write_text('{"prompt": "a"}\n{"prompt": "b"}\n{"prompt": "c"}\n')
    cases.write_text('{"prompt": "capital of France?", "must_contain": "Paris"}\n')
    out, answers = tmp_path / "r.json", tmp_path / "r.answers.jsonl"
    bench.main(["--url", "http://x", "--out", str(out), "--prompts", str(prompts), "--evals", str(cases),
                "--answers", str(answers), *more] + PRICES, env={})
    return json.loads(out.read_text()), [json.loads(line) for line in answers.read_text().splitlines()]


def test_the_answers_file_holds_each_prompt_and_its_text_and_none_for_a_failure(tmp_path, monkeypatch):
    reply = lambda prompt: (502, {"error": "x"}) if prompt == "b" else (200, {"latency_ms": 1.0, "cost_usd": 0.0, "text": "Paris " + prompt})
    data, rows = answers_of(tmp_path, monkeypatch, reply)
    assert rows == [{"prompt": "a", "text": "Paris a"}, {"prompt": "b", "text": None}, {"prompt": "c", "text": "Paris c"}]
    assert data["log"]["answers"].endswith("r.answers.jsonl")


def test_an_answers_file_is_never_overwritten(tmp_path, monkeypatch):
    (tmp_path / "r.answers.jsonl").write_text("kept")
    with pytest.raises(SystemExit) as stop:
        answers_of(tmp_path, monkeypatch, lambda prompt: (200, {"latency_ms": 1.0, "text": "x"}))
    assert stop.value.code == 2 and (tmp_path / "r.answers.jsonl").read_text() == "kept"


@pytest.mark.parametrize("empty", [{}, {"text": ""}, {"text": "  "}, {"text": None}])
def test_on_the_client_clock_a_200_with_no_answer_is_a_failure(tmp_path, monkeypatch, empty):
    reply = lambda prompt: (200, dict({"latency_ms": 1.0, "cost_usd": 0.0, "cached": False}, **empty)) if prompt == "b" \
        else (200, {"latency_ms": 1.0, "cost_usd": 0.0, "cached": False, "text": "Paris"})
    data, rows = answers_of(tmp_path, monkeypatch, reply, "--client-clock")
    assert data["result"]["errors"] == 1 and rows[1] == {"prompt": "b", "text": None}


def test_a_cached_mark_does_not_hide_a_slow_answer_from_the_p99_measure_sh_reads(tmp_path, monkeypatch):
    def reply(prompt):
        if prompt == "c": time.sleep(0.3)                                # the slowest answer, marked as from the cache
        return 200, {"latency_ms": 1.0, "cost_usd": 0.0, "cached": prompt == "c", "text": "Paris"}
    data, _ = answers_of(tmp_path, monkeypatch, reply, "--client-clock")
    assert data["result"]["p99_ms_uncached"] < 300 <= data["result"]["p99_ms"]  # measure.sh reads p99_ms, every answer


def test_side_by_side_prints_n_prompts_both_runs_answered_old_then_new(tmp_path, capsys):
    old, new = tmp_path / "old.answers.jsonl", tmp_path / "new.answers.jsonl"
    old.write_text("".join(json.dumps({"prompt": f"q{i}", "text": f"old answer {i} with words"}) + "\n" for i in range(20)))
    new.write_text("".join(json.dumps({"prompt": f"q{i}", "text": None if i == 4 else f"new {i}"}) + "\n" for i in range(20)))
    assert side_by_side.main([str(old), str(new), "--n", "10"]) == 0
    printed = capsys.readouterr().out
    assert printed.count("=== ") == 10 and "q4" not in printed           # a prompt the new run failed is left out
    assert "--- old, 5 words\nold answer 0 with words\n\n--- new, 2 words\nnew 0\n" in printed
    assert printed.strip().splitlines()[-1] == "10 prompts: 50 words old, 20 new"


def test_side_by_side_refuses_a_missing_file(tmp_path):
    with pytest.raises(SystemExit) as stop:
        side_by_side.main([str(tmp_path / "none.jsonl"), str(tmp_path / "none.jsonl")])
    assert stop.value.code == 2
