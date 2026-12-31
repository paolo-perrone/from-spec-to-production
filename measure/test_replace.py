"""Offline tests of measure/replace.py. Every limit here was worked out by hand before the code ran."""
import copy
import hashlib
import json

import pytest

from gateway import bench
from measure import replace
from measure.test_bench_adapter import TEMPLATE, _files, _Service, service

CASES = [{"prompt": f"case {i}", "must_contain": "Yes"} for i in range(20)]
TEXT = "".join(json.dumps(c) + "\n" for c in CASES)


def run(slower=0, lost=0, prompts=200):
    """A run whose first ``slower`` answers took 30 s and the rest 10, and whose last ``lost`` prompts got no answer."""
    rows = [{"kind": "prompt", "index": i, "status": 200, "error": None, "cached": False,
             "wall_ms": 30000.0 if i < slower else 10000.0} for i in range(prompts)]
    for row in rows[prompts - lost:] if lost else []:
        row.update(status=502, error="upstream_unavailable")
    rows += [{"kind": "eval", "index": i, "status": 200, "error": None, "cached": False, "wall_ms": 5000.0,
              "text": "yes, it is"} for i in range(20)]
    return {"log": {"prompts_sha256": "p", "evals_sha256": hashlib.sha256(TEXT.encode()).hexdigest(), "workers": 2,
                    "url": "http://x"}, "result": {"requests": prompts}, "rows": rows}


def old_run(lost=0):
    side = run(lost=lost)
    for row in side["rows"]:
        row["wall_ms"] = 20000.0
    return side


def decide(tmp_path, old, new, capsys):
    paths = []
    for name, side in (("old", old), ("new", new)):
        paths.append(tmp_path / f"{name}.json")
        paths[-1].write_text(json.dumps(side))
    (tmp_path / "cases.jsonl").write_text(TEXT)
    code = replace.main([*map(str, paths), "--evals", str(tmp_path / "cases.jsonl")])
    said = capsys.readouterr()
    return code, said.out + said.err


def test_all_3_hold(tmp_path, capsys):
    code, said = decide(tmp_path, old_run(), run(), capsys)
    assert code == 0 and said.count("HOLDS") == 3 and said.endswith("REPLACE\n")


@pytest.mark.parametrize("slower, code", [(112, 0), (113, 1)])
def test_slower_on_113_of_200_is_beyond_chance(tmp_path, capsys, slower, code):
    assert decide(tmp_path, old_run(), run(slower=slower), capsys)[0] == code


@pytest.mark.parametrize("slower, code", [(106, 0), (107, 1)])
def test_with_190_shared_answers_the_limit_is_107(tmp_path, capsys, slower, code):
    got, said = decide(tmp_path, old_run(lost=10), run(slower=slower), capsys)
    assert got == code and f"slower on {slower} of the 190" in said


@pytest.mark.parametrize("before, now, code", [(21, 33, 0), (21, 34, 1), (12, 22, 0), (12, 23, 1), (32, 46, 0), (32, 47, 1)])
def test_lost_answers_beyond_chance_depend_on_what_the_old_side_lost(tmp_path, capsys, before, now, code):
    assert decide(tmp_path, old_run(lost=before), run(lost=now), capsys)[0] == code


def test_one_right_answer_turned_wrong_keeps_the_old_one(tmp_path, capsys):
    new = run()
    new["rows"][200 + 7]["text"] = "no"
    code, said = decide(tmp_path, old_run(), new, capsys)
    assert code == 1 and "1 of the 20 the old side got right turned wrong (test questions 7" in said


def test_a_wrong_answer_that_was_wrong_before_is_no_turn(tmp_path, capsys):
    old, new = old_run(), run()
    old["rows"][207]["text"] = new["rows"][207]["text"] = "no"
    assert decide(tmp_path, old, new, capsys)[0] == 0


@pytest.mark.parametrize("change", [{"status": 502, "error": "upstream_unavailable", "text": None},
                                    {"error": "upstream_interrupted", "text": None}, {"text": ""}])
def test_a_test_question_with_no_answer_is_lost_and_never_wrong(tmp_path, capsys, change):
    new = run()
    new["rows"][207].update(change)
    code, said = decide(tmp_path, old_run(), new, capsys)
    assert code == 0 and "0 of the 19" in said and "0 of 220 before, 1 of 220 now" in said


def test_a_stream_that_broke_after_its_first_words_is_lost(tmp_path, capsys):
    new = run()
    new["rows"][3].update(error="upstream_interrupted", first_wall_ms=900.0)
    assert "0 of 220 before, 1 of 220 now" in decide(tmp_path, old_run(), new, capsys)[1]


def test_a_request_that_never_reached_the_service_is_lost_and_named(tmp_path, capsys):
    new = run()
    new["rows"][3].update(status=0, error="ConnectError")
    said = decide(tmp_path, old_run(), new, capsys)[1]
    assert "1 of its requests never reached the service" in said and "1 of 220 now" in said


def broken(change):
    side = copy.deepcopy(run())
    change(side)
    return side


@pytest.mark.parametrize("change, why", [
    (lambda s: s["log"].update(prompts_sha256="other"), "different questions"),
    (lambda s: s["log"].update(evals_sha256="other"), "different test questions"),
    (lambda s: s["log"].update(workers=5), "different number sent at once"),
    (lambda s: s["log"].pop("prompts_sha256"), "doesn't record which questions"),
    (lambda s: s["rows"].pop(0), "holds 199 rows"),
    (lambda s: s["rows"].pop(), "the same rows"),
    (lambda s: s["rows"][0].update(cached=True), "cache"),
    (lambda s: s.pop("rows"), "no result of this benchmark"),
    (lambda s: [r.update(status=502) for r in s["rows"]], "no prompt was answered on both sides"),
    (lambda s: s["rows"][5].pop("wall_ms"), "field missing"),
    (lambda s: s["rows"][5].pop("kind"), "field missing"),
    (lambda s: s["rows"][205].pop("text"), "field missing"),
    (lambda s: s["rows"][5].update(wall_ms=None), "field missing"),
    (lambda s: s["log"].update(latency_from="client"), "--client-clock"),
])
def test_what_cannot_be_compared_is_refused(tmp_path, capsys, change, why):
    code, said = decide(tmp_path, old_run(), broken(change), capsys)
    assert code == 2 and said.startswith("REFUSED") and why in said


def test_one_file_given_twice_a_missing_file_and_other_test_questions_are_refused(tmp_path, capsys):
    decide(tmp_path, old_run(), run(), capsys)
    old, new, cases = (str(tmp_path / n) for n in ("old.json", "new.json", "cases.jsonl"))
    assert replace.main([old, old, "--evals", cases]) == 2
    assert replace.main([old, str(tmp_path / "none.json"), "--evals", cases]) == 2
    (tmp_path / "cases.jsonl").write_text(TEXT + TEXT)
    assert replace.main([old, new, "--evals", cases]) == 2
    assert "not the file of test questions" in capsys.readouterr().err


def test_with_no_test_question_to_compare_the_old_one_stays(tmp_path, capsys):
    new = run()
    for row in new["rows"][200:]:
        row.update(status=502, error="upstream_unavailable", text=None)
    old = old_run(lost=20)  # so that the lost answers alone would pass
    code, said = decide(tmp_path, old, new, capsys)
    assert code == 1 and "FAILS   right answers: 0 of the 0" in said and "HOLDS   lost answers: 20 of 220 before, 20 of 220 now" in said


def test_a_long_test_question_is_read_on_its_last_line(tmp_path, capsys, monkeypatch):
    case = {"prompt": "Which policy wins? end with `WINNING_POLICY: <POL-ID>`", "must_contain": "POL-7"}
    monkeypatch.setattr(replace.json, "loads", lambda text, real=json.loads: case if '"case 3"' in text else real(text))
    old, new = old_run(), run()
    old["rows"][203]["text"] = "WINNING_POLICY: POL-7"
    new["rows"][203]["text"] = "POL-7 loses to POL-9. WINNING_POLICY: POL-9"
    code, said = decide(tmp_path, old, new, capsys)
    assert code == 1 and "(test questions 3," in said


def test_both_lengths_are_printed_and_decide_nothing(tmp_path, capsys):
    old, new = old_run(), run()
    old["result"].update(typical_words=520, with_code=0.39)
    new["result"].update(typical_words=300, with_code=0.2)
    code, said = decide(tmp_path, old, new, capsys)
    assert code == 0 and "old: typical answer 520 words, with code 39%" in said and "new: typical answer 300 words, with code 20%" in said


def through_the_adapter(tmp_path, url, *more):
    """The benchmark on a service that reports no time of its own, with question 3 answered empty."""
    _Service.replies = {"q3": {"answer": ""}, "capital of France?": {"answer": "Paris."}}
    out = tmp_path / "adapter.json"
    bench.main(["--adapter", str(TEMPLATE), "--url", url, "--out", str(out), *more, *_files(tmp_path)], env={})
    assert json.loads(out.read_text())["log"]["latency_from"] == "client"
    return out


def test_a_run_on_a_service_that_reports_no_time_is_read_and_its_empty_answer_is_lost(tmp_path, service):
    side = replace.load(through_the_adapter(tmp_path, service))
    assert [r["index"] for r in side["rows"] if r["kind"] == "prompt" and replace.is_lost(r)] == [3]


def test_the_same_run_with_the_client_clock_option_hides_its_empty_answer_so_it_is_refused(tmp_path, service):
    with pytest.raises(replace.Refused, match="--client-clock"):
        replace.load(through_the_adapter(tmp_path, service, "--client-clock"))
