"""Offline tests for the compare command (python -m measure.compare)."""
import copy
import json
from pathlib import Path

import pytest

from measure import compare

ROOT = Path(__file__).resolve().parent.parent
BASELINE = ROOT / "results" / "bench-baseline-1.json"


def _run(tmp_path, change, name="new.json"):
    data = json.loads(BASELINE.read_text())
    change(data)
    path = tmp_path / name
    path.write_text(json.dumps(data))
    return path


def test_the_baseline_against_itself_holds_and_prints_both_p99s_with_no_verdict(capsys):
    assert compare.main([str(BASELINE), str(BASELINE)]) == 0
    out = capsys.readouterr().out
    assert "172.0 s       172.0 s" in out and compare.P99_NOTE in out and "Held:" in out
    assert "faster" not in out and "slower" not in out


@pytest.mark.parametrize("change, condition", [
    (lambda d: d["log"].update(workers=3), "prompts at once"),
    (lambda d: d["prices"].update(fast_input_per_m=3.0), "prices"),
    (lambda d: d["log"].update(prompts="my_prompts.jsonl"), "prompt file"),
    (lambda d: d["log"].update(evals="my_cases.jsonl"), "eval file"),
    (lambda d: d["log"].update(latency_from="client"), "time was read"),
])
def test_runs_made_under_different_conditions_are_refused(tmp_path, capsys, change, condition):
    assert compare.main([str(BASELINE), str(_run(tmp_path, change))]) == 2
    err = capsys.readouterr()
    assert "REFUSED" in err.err and condition in err.err and err.out == ""


def test_a_file_recorded_with_its_full_path_is_the_same_file(tmp_path):
    new = _run(tmp_path, lambda d: d["log"].update(prompts=str(ROOT / "bench" / "prompts.jsonl")))
    assert compare.main([str(BASELINE), str(new)]) == 0


def test_two_runs_with_hashes_compare_by_hash(tmp_path):
    def hashed(h):
        return lambda d: d["log"].update(prompts_sha256=h, evals_sha256="e")
    base = _run(tmp_path, hashed("a"), "base.json")
    assert compare.main([str(base), str(_run(tmp_path, hashed("a")))]) == 0
    assert compare.main([str(base), str(_run(tmp_path, hashed("b"), "other.json"))]) == 2


@pytest.mark.parametrize("change, says, code", [
    (lambda r: r.update(errors=24, error_rate=0.12), "NOT CLEAR: errors rose", 3),            # 3 runs of the same code were 13 points apart
    (lambda r: r.update(errors=50, error_rate=0.25), "WORSE: errors rose", 1),
    (lambda r: r.update(eval_pass_rate=0.80), "NOT CLEAR: eval pass rate fell", 3),
    (lambda r: r.update(eval_pass_rate=0.75), "WORSE: eval pass rate fell", 1),
    (lambda r: r.update(cost_usd_per_request=0.0300 * 1.11), "WORSE: cost per request rose", 1),
    (lambda r: r.update(errors=24, error_rate=0.12, cost_usd_per_request=0.0300 * 1.11), "NOT CLEAR: errors rose", 1),
])
def test_a_number_that_got_worse_exits_3_within_chance_and_1_beyond_it(tmp_path, capsys, change, says, code):
    assert compare.main([str(BASELINE), str(_run(tmp_path, lambda d: change(d["result"])))]) == code
    assert says in capsys.readouterr().out


def test_a_slower_p99_alone_and_a_10_percent_cost_rise_still_hold(tmp_path):
    def change(d):
        d["result"].update(p99_ms_uncached=300000.0, p99_ms=300000.0,
                           cost_usd_per_request=d["result"]["cost_usd_per_request"] * 1.10)
    assert compare.main([str(BASELINE), str(_run(tmp_path, change))]) == 0


def test_a_run_with_no_cost_is_compared_on_the_rest(tmp_path, capsys):
    def no_cost(d):
        d["result"]["cost_usd_per_request"] = None
    base = _run(tmp_path, no_cost, "base.json")
    assert compare.main([str(base), str(_run(tmp_path, no_cost))]) == 0
    out = capsys.readouterr().out
    assert "Cost not compared" in out and "Held: errors and eval pass rate." in out


def test_the_readme_pair_compares_a_run_with_the_same_prices_and_no_model_ids(tmp_path):
    # The README's benchmark command passes no --fast-model, so its result records no model ids.
    def no_models(d):
        d["prices"].pop("fast_model")
        d["prices"].pop("strong_model")
    assert compare.main([str(BASELINE), str(_run(tmp_path, no_models))]) == 0


def test_a_different_model_id_recorded_by_both_runs_is_refused(tmp_path, capsys):
    assert compare.main([str(BASELINE), str(_run(tmp_path, lambda d: d["prices"].update(fast_model="other")))]) == 2
    assert "fast_model" in capsys.readouterr().err


def test_a_missing_file_is_refused_in_a_sentence(tmp_path, capsys):
    assert compare.main([str(BASELINE), str(tmp_path / "nowhere.json")]) == 2
    err = capsys.readouterr().err
    assert err.startswith("REFUSED: cannot read a result file") and "Traceback" not in err
