"""Offline tests of measure/level_rule.py, the rule that picks low or medium thinking. Written before any call."""
import hashlib
import json
from pathlib import Path

import pytest

from measure import first_words, level_rule

ROOT = Path(__file__).resolve().parent.parent
READ = lambda name: [json.loads(line) for line in (ROOT / name).read_text().splitlines()]
PLANNED = first_words.calls(first_words.questions(READ("evals/cases.jsonl"), [r["prompt"] for r in READ("bench/prompts.jsonl")]), level_rule.LEVELS)


def result(sooner=20, **log):
    """All 40 calls, every answer right, low sooner than medium on the first ``sooner`` questions."""
    rows = []
    for index, one in enumerate(PLANNED):
        first = 5000 if one["level"] == "low" else (9000 if one["question"] < sooner else 4000)
        row = {"index": index, "question": one["question"], "kind": one["kind"], "level": one["level"], "prompt": one["prompt"][:60],
               "first_text_ms": first, "thoughts": 500 if one["level"] == "low" else 1500, "words": 300,
               "finish": "FinishReason.STOP"}
        if one["case"]:
            row.update(answer=said(one["case"], one["case"]["must_contain"]), right=True)
        rows.append(row)
    return {"log": {"dry_run": False, "model": "gemini-4-hydrogen", "levels": ["low", "medium"],
                    "asked_for": len(rows), "stopped": None,
                    "sha256": {n: hashlib.sha256((ROOT / n).read_bytes()).hexdigest() for n in first_words.COMMITTED}, **log}, "rows": rows}


def said(case, value):
    return case["prompt"].rsplit("end with `", 1)[1].split("<")[0] + value


def lose(row):
    row.update(error="ServerError 504", first_text_ms=None, finish=None, read_by_hand="lost: 504 from Google", **({"right": None, "answer": ""} if row["kind"] == "long" else {}))


def wrong(row):
    row.update(right=False, answer=row["answer"] + "9")


def cut(row, reading=None):
    """The stream ended with no error and no end mark: the answer looks whole and isn't."""
    row.update(finish=None, **({"answer": "Step 12: the hold is", "right": False} if row["kind"] == "long" else {}))
    if reading:
        row["read_by_hand"] = reading


def split(data, *ends):
    """The same calls in several files, each run stopped after the call where its file ends, the last one excepted."""
    files, start = [], 0
    for end in (*ends, len(data["rows"])):
        rows = data["rows"][start:end]
        stopped = "3 calls in a row gave no good answer" if end in ends else None
        files.append({"log": {**data["log"], "asked_for": len(data["rows"]) - start, "stopped": stopped}, "rows": rows})
        start = end
    return files


def low_long(data):
    return [r for r in data["rows"] if r["kind"] == "long" and r["level"] == "low"]


def answer(tmp_path, capsys, data, *more):
    paths = []
    for n, one in enumerate((data, *more)):
        paths.append(tmp_path / f"{n}.json")
        paths[-1].write_text(json.dumps(one))
    code = level_rule.main([str(p) for p in paths])
    out = capsys.readouterr()
    return code, out.out.splitlines()[-1] if out.out else out.err


def test_low_when_all_3_hold(tmp_path, capsys):
    assert answer(tmp_path, capsys, result()) == (0, "low")


@pytest.mark.parametrize("sooner, level", [(15, "low"), (14, "medium")])
def test_low_has_to_start_sooner_on_15_of_20(tmp_path, capsys, sooner, level):
    assert answer(tmp_path, capsys, result(sooner)) == (0, level)


def test_a_tie_is_not_sooner(tmp_path, capsys):
    data = result(15)
    data["rows"][1]["first_text_ms"] = data["rows"][0]["first_text_ms"]
    assert answer(tmp_path, capsys, data) == (0, "medium")


def test_a_question_that_lost_its_medium_call_is_not_sooner(tmp_path, capsys):
    data = result(15)
    lose(data["rows"][1])
    assert answer(tmp_path, capsys, data) == (0, "medium")


@pytest.mark.parametrize("lost, level", [(1, "low"), (2, "medium")])
def test_9_of_the_10_long_ones_have_to_come_back_at_low(tmp_path, capsys, lost, level):
    data = result()
    for row in low_long(data)[:lost]:
        lose(row)
    assert answer(tmp_path, capsys, data) == (0, level)


def test_one_wrong_long_answer_at_low_is_enough_for_medium(tmp_path, capsys):
    data = result()
    wrong(low_long(data)[9])
    assert answer(tmp_path, capsys, data) == (0, "medium")


def test_a_wrong_answer_at_medium_changes_nothing(tmp_path, capsys):
    data = result()
    wrong(data["rows"][1])
    assert answer(tmp_path, capsys, data) == (0, "low")


def test_without_the_owners_yes_it_is_medium(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(level_rule, "OWNERS_YES", "")
    assert answer(tmp_path, capsys, result()) == (0, "medium")


def test_the_first_5_and_the_other_35_are_read_together_and_neither_alone(tmp_path, capsys):
    a, b = result(), result()
    a["rows"], b["rows"] = a["rows"][:5], b["rows"][5:]
    a["log"]["asked_for"], b["log"]["asked_for"] = 5, 35
    assert answer(tmp_path, capsys, a, b) == (0, "low")
    assert answer(tmp_path, capsys, b)[0] == 2
    assert answer(tmp_path, capsys, a, b, a)[0] == 2


def test_a_stopped_run_continued_once_is_judged_with_its_failed_calls_kept(tmp_path, capsys):
    data = result()
    for row in data["rows"][11:14]:  # medium on question 5, both levels on question 6: 1 long answer lost at low
        lose(row)
    assert answer(tmp_path, capsys, *split(data, 14)) == (0, "low")
    lose(low_long(data)[9])
    assert answer(tmp_path, capsys, *split(data, 14)) == (0, "medium")


def test_a_run_that_needs_a_second_continuation_gets_no_answer(tmp_path, capsys):
    code, said_ = answer(tmp_path, capsys, *split(result(), 14, 25))
    assert code == 2 and "stopped 2 times" in said_


def test_a_run_cut_off_with_no_word_of_it_counts_as_a_stop(tmp_path, capsys):
    files = split(result(), 14, 25)
    for one in files:
        one["log"]["stopped"] = None  # someone stopped the script: fewer rows than it was asked for
    assert answer(tmp_path, capsys, *files)[0] == 2
    assert answer(tmp_path, capsys, *split(result(), 14)) == (0, "low")


def test_a_stop_at_the_very_last_call_needs_no_continuation(tmp_path, capsys):
    files = split(result(), 14)
    files[1]["log"]["stopped"] = "3 calls in a row gave no good answer"
    assert answer(tmp_path, capsys, *files) == (0, "low")


def test_a_failed_call_asked_again_gets_no_answer(tmp_path, capsys):
    data = result()
    files = split(data, 14)
    files[1]["rows"].insert(0, dict(data["rows"][13]))
    code, said_ = answer(tmp_path, capsys, *files)
    assert code == 2 and "asked twice" in said_


@pytest.mark.parametrize("finish", [None, "FinishReason.MAX_TOKENS", "FinishReason.SAFETY", "MAX_TOKENS", ""])
def test_no_answer_while_a_finish_is_not_stop_and_nobody_read_the_row(tmp_path, capsys, finish):
    data = result()
    data["rows"][0]["finish"] = finish
    code, said_ = answer(tmp_path, capsys, data)
    assert code == 2 and "by hand" in said_ and "question 0 at low" in said_
    data["rows"][0]["read_by_hand"] = None
    assert answer(tmp_path, capsys, data)[0] == 2
    data["rows"][0]["read_by_hand"] = "whole: it ends on its last line"
    assert answer(tmp_path, capsys, data) == (0, "low")


def test_a_failed_call_waits_for_its_reading_too(tmp_path, capsys):
    data = result()
    lose(data["rows"][2])
    del data["rows"][2]["read_by_hand"]
    assert answer(tmp_path, capsys, data)[0] == 2


def test_an_answer_read_as_cut_is_lost_and_never_wrong(tmp_path, capsys):
    data = result()
    cut(low_long(data)[3])
    assert answer(tmp_path, capsys, data)[0] == 2
    cut(low_long(data)[3], "lost: it stops in the middle of step 12")
    assert answer(tmp_path, capsys, data) == (0, "low")
    cut(low_long(data)[4], "lost: it stops in the middle of step 12")
    assert answer(tmp_path, capsys, data) == (0, "medium")  # 8 of 10 came back


def test_an_answer_read_as_whole_keeps_its_wrong_mark(tmp_path, capsys):
    data = result()
    wrong(low_long(data)[3])
    low_long(data)[3].update(finish=None, read_by_hand="whole: it ends on its last line")
    assert answer(tmp_path, capsys, data) == (0, "medium")


def test_a_short_answer_read_as_cut_is_not_sooner(tmp_path, capsys):
    data = result(15)
    cut(data["rows"][2], "lost: it stops in the middle of a sentence")
    assert answer(tmp_path, capsys, data) == (0, "medium")


def test_the_readings_are_printed(tmp_path, capsys):
    data = result()
    cut(data["rows"][2], "lost: it stops in the middle of a sentence")
    (tmp_path / "r.json").write_text(json.dumps(data))
    assert level_rule.main([str(tmp_path / "r.json")]) == 0
    assert "question 1 at low, finish None: lost: it stops in the middle of a sentence" in capsys.readouterr().out


def fail_read_as_whole(data):
    lose(data["rows"][0])
    data["rows"][0]["read_by_hand"] = "whole: fine"


@pytest.mark.parametrize("change, why", [
    (lambda d: d["rows"][0].update(read_by_hand="lost: I don't like it"), "takes no reading"),
    (lambda d: d["rows"][0].update(finish=None, read_by_hand="looks fine"), "has to open with"),
    (lambda d: d["rows"][0].update(finish=None, read_by_hand="lost:"), "has to open with"),
    (lambda d: d["rows"][0].update(finish=None, read_by_hand=""), "has to open with"),
    (lambda d: d["rows"][0].update(finish=None, read_by_hand=True), "no result"),
    (fail_read_as_whole, "can't be read as whole"),
    (lambda d: d["rows"][0].pop("finish"), "no result"),
    (lambda d: d["log"].pop("asked_for"), "no result"),
    (lambda d: d["log"].update(dry_run=True), "stand-in"),
    (lambda d: d["log"].update(model="gemini-4-neon"), "gemini-4-neon"),
    (lambda d: d["log"].update(levels=["medium", "low"]), "asked"),
    (lambda d: d["log"]["sha256"].update({"measure/level_rule.py": "x"}), "changed after"),
    (lambda d: d["log"]["sha256"].pop("bar.json"), "no result"),
    (lambda d: d["rows"].pop(), "39 of the 40"),
    (lambda d: d["rows"][0].update(right=False), "doesn't fit"),
    (lambda d: d["rows"][0].update(answer="FINAL_BALANCE: 1"), "doesn't fit"),
    (lambda d: d["rows"][2].update(prompt="another question"), "not the one"),
    (lambda d: d["rows"][0].pop("index"), "no result"),
])
def test_what_it_cant_judge_gets_no_answer(tmp_path, capsys, change, why):
    data = result()
    change(data)
    code, said_ = answer(tmp_path, capsys, data)
    assert code == 2 and said_.startswith("REFUSED") and why in said_


def test_a_missing_file_and_no_file_get_no_answer(tmp_path):
    assert level_rule.main([str(tmp_path / "none.json")]) == level_rule.main([]) == 2


def test_it_reads_what_the_script_writes(tmp_path, monkeypatch, capsys):
    """The 2 scripts end to end: a stand-in in the model's place, right at both levels, sooner at low."""
    cases = {q["prompt"]: q["case"] for q in PLANNED if q["case"]}

    def model(prompt, level):
        pieces = list(first_words.stand_in(prompt, level))
        pieces[-1].candidates[0].content.parts[0].text = said(cases[prompt], cases[prompt]["must_contain"]) if prompt in cases else "done"
        yield pieces[0]
        first_words.time.sleep(0.005 if level == "low" else 0.03)
        yield from pieces[1:]

    monkeypatch.setattr(first_words, "gemini", lambda *a: (model, "stand-in"))
    monkeypatch.setattr(first_words, "not_committed", lambda: [])
    paths = [str(tmp_path / "1.json"), str(tmp_path / "2.json")]
    base = ["--levels", "low,medium", "--project", "secret-project-name"]
    first_words.main([*base, "--first", "5", "--out", paths[0]])
    first_words.main([*base, "--skip", "5", "--out", paths[1]])
    capsys.readouterr()
    assert level_rule.main(paths) == 0
    assert capsys.readouterr().out.splitlines()[-1] == "low"
    assert not any("secret-project-name" in Path(p).read_text() for p in paths)
