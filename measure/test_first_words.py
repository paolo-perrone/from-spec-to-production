"""Offline tests of measure/first_words.py and measure/right_answer.py, on a stand-in for the model. No call is made."""
import json
import subprocess
from pathlib import Path

import pytest

from measure import first_words
from measure.right_answer import right

ROOT = Path(__file__).resolve().parent.parent
CASES = [json.loads(line) for line in (ROOT / "evals" / "cases.jsonl").read_text().splitlines()]
LONG = [c for c in CASES if len(c["prompt"]) > 8000]


def dry(tmp_path, *more):
    out = tmp_path / f"first-{len(list(tmp_path.iterdir()))}.json"
    first_words.main(["--dry-run", "--levels", "low,medium", "--out", str(out), *more])
    return json.loads(out.read_text())


def test_20_questions_are_asked_at_both_levels_in_turns_a_long_one_first(tmp_path):
    rows = dry(tmp_path)["rows"]
    assert [r["level"] for r in rows] == ["low", "medium"] * 20
    assert [r["kind"] for r in rows[:5]] == ["long", "long", "short", "short", "long"]
    assert all(a["question"] == b["question"] and a["prompt"] == b["prompt"] for a, b in zip(rows[::2], rows[1::2]))
    assert len({r["question"] for r in rows if r["kind"] == "long"}) == len({r["question"] for r in rows if r["kind"] == "short"}) == 10


def test_the_level_that_is_sent_is_the_level_in_the_row(tmp_path, monkeypatch):
    sent, real = [], first_words.stand_in

    def watch(prompt, level):
        sent.append((prompt[:60], level))
        yield from real(prompt, level)

    monkeypatch.setattr(first_words, "stand_in", watch)
    rows = dry(tmp_path)["rows"]
    assert [(r["prompt"], r["level"]) for r in rows] == sent and len(sent) == 40


def test_the_real_call_carries_the_level_and_the_gateways_settings(monkeypatch):
    import google.genai

    asked = []

    class Client:
        def __init__(self, **kwargs):
            self.models, self.kwargs = self, kwargs
            assert kwargs["http_options"].retry_options.attempts == 1

        def generate_content_stream(self, model, contents, config):
            asked.append((model, contents, str(config.thinking_config.thinking_level).split(".")[-1].lower(),
                          config.max_output_tokens, config.http_options.timeout))
            return iter(())

    monkeypatch.setattr(google.genai, "Client", Client)
    call, _ = first_words.gemini("p", "global", "gemini-4-hydrogen")
    list(call("one", "low")), list(call("two", "medium"))
    assert asked == [("gemini-4-hydrogen", "one", "low", 8448, 90000), ("gemini-4-hydrogen", "two", "medium", 8448, 90000)]


def test_the_answer_text_is_timed_and_kept_and_the_thinking_is_not(tmp_path):
    rows = dry(tmp_path)["rows"]
    assert all(r["first_text_ms"] >= (20 if r["level"] == "low" else 40) for r in rows)
    assert all(r["answer_start"] == "first words and the rest" and r["thought_pieces"] == 1 for r in rows)
    assert {(r["level"], r["thoughts"]) for r in rows} == {("low", 100), ("medium", 200)}


def test_a_long_answer_is_marked_and_a_short_one_is_not():
    stream = lambda *texts: lambda prompt, level: saying(texts)
    good = first_words.time_one(stream("The sum. ", f"FINAL_BALANCE: {LONG[0]['must_contain']}"), "q", "low", LONG[0])
    bad = first_words.time_one(stream("FINAL_BALANCE: 1"), "q", "low", LONG[0])
    short = first_words.time_one(stream("hi"), "q", "low")
    assert (good["right"], bad["right"]) == (True, False) and "right" not in short
    assert good["answer"] == "The sum. FINAL_BALANCE: 252" and short["answer"] == "hi"


def saying(texts):
    from types import SimpleNamespace as N
    for text in texts:
        yield N(candidates=[N(content=N(parts=[N(text=text, thought=False)]), finish_reason="STOP")], usage_metadata=None)


def test_a_call_that_breaks_after_its_first_words_is_no_good_answer_and_has_no_mark():
    def breaks(prompt, level):
        yield from saying(["FINAL_BALANCE: 252"])
        raise TimeoutError("read timed out")

    row = first_words.time_one(breaks, "q", "low", LONG[0])
    assert row["error"] == "TimeoutError" and row["first_text_ms"] is not None
    assert not first_words.answered(row) and row["right"] is None


def test_the_first_5_and_the_other_35_are_the_40_with_none_made_twice(tmp_path):
    first, rest, whole = dry(tmp_path, "--first", "5"), dry(tmp_path, "--skip", "5"), dry(tmp_path)
    assert [len(r["rows"]) for r in (first, rest)] == [5, 35]
    names = lambda r: [(row["index"], row["question"], row["level"], row["prompt"]) for row in r["rows"]]
    assert names(first) + names(rest) == names(whole)


def test_3_failed_calls_in_a_row_stop_the_run_and_keep_what_came_back(tmp_path, monkeypatch):
    sent, good = [], first_words.stand_in

    def mixed(prompt, level):
        sent.append(prompt)
        if len(sent) in (1, 2, 4, 5, 6):  # 2 failures, a good answer, then 3 failures
            raise TimeoutError("read timed out")
        yield from good(prompt, level)

    monkeypatch.setattr(first_words, "stand_in", mixed)
    out = tmp_path / "first.json"
    with pytest.raises(SystemExit, match="stopped after 6 of 40 calls.*continued once: --skip 6 and a new --out"):
        first_words.main(["--dry-run", "--levels", "low,medium", "--out", str(out)])
    result = json.loads(out.read_text())
    assert len(sent) == len(result["rows"]) == 6 and result["log"]["stopped"]


@pytest.mark.parametrize("asked, more", [
    (["--first", "5"], "--skip 3 --first 2 and"),  # the first 5 are still read by hand before the other 35
    (["--first", "3"], "--skip 3 and"),
    (["--skip", "5"], "--skip 8 and"),
    (["--skip", "37"], "No call is left to make"),
])
def test_a_stopped_run_says_which_call_comes_next(tmp_path, monkeypatch, asked, more):
    def fails(prompt, level):
        raise TimeoutError("read timed out")
        yield

    monkeypatch.setattr(first_words, "stand_in", fails)
    with pytest.raises(SystemExit, match=more):
        first_words.main(["--dry-run", "--levels", "low,medium", *asked, "--out", str(tmp_path / "first.json")])


def test_a_result_that_cant_be_written_makes_no_call(tmp_path, monkeypatch):
    monkeypatch.setattr(first_words, "time_one", lambda *a: pytest.fail("a call was made"))
    with pytest.raises(SystemExit, match="no call was made"):
        first_words.main(["--dry-run", "--levels", "low,medium", "--out", str(tmp_path / "no-such-folder" / "first.json")])


def test_a_run_cut_off_halfway_keeps_the_rows_it_paid_for_and_is_never_overwritten(tmp_path, monkeypatch):
    real, made = first_words.time_one, []

    def cut(*args):
        made.append(1)
        if len(made) == 4:
            raise KeyboardInterrupt
        return real(*args)

    monkeypatch.setattr(first_words, "time_one", cut)
    out = tmp_path / "first.json"
    args = ["--dry-run", "--levels", "low,medium", "--out", str(out)]
    with pytest.raises(KeyboardInterrupt):
        first_words.main(args)
    assert len(json.loads(out.read_text())["rows"]) == 3
    with pytest.raises(SystemExit, match="never overwritten"):
        first_words.main(args)


@pytest.mark.parametrize("levels", ["low, medium", "low,low", "Low", "minimal", ""])
def test_a_wrong_level_name_makes_no_call(tmp_path, levels):
    with pytest.raises(SystemExit):
        first_words.main(["--dry-run", "--levels", levels, "--out", str(tmp_path / "x.json")])
    assert not list(tmp_path.iterdir())


def test_no_paid_call_is_made_while_the_rule_is_not_committed(tmp_path, monkeypatch):
    monkeypatch.setattr(first_words, "not_committed", lambda: ["measure/level_rule.py"])
    monkeypatch.setattr(first_words, "gemini", lambda *a: pytest.fail("a client was made"))
    with pytest.raises(SystemExit, match="commit first.*level_rule"):
        first_words.main(["--levels", "low,medium", "--project", "p", "--out", str(tmp_path / "x.json")])


def test_a_new_file_a_changed_one_and_a_staged_one_are_all_not_committed(tmp_path):
    git = lambda *args: subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True, capture_output=True)
    git("init", "-q")
    for name in ("same", "changed", "staged"):
        (tmp_path / name).write_text("1")
    git("add", ".")
    git("commit", "-qm", "one")
    for name in ("changed", "staged", "new"):
        (tmp_path / name).write_text("2")
    git("add", "staged")
    assert first_words.not_committed(tmp_path, ("same", "changed", "staged", "new")) == ["changed", "staged", "new"]


def test_the_ceilings_the_page_names_hold():
    planned = first_words.calls(first_words.questions(CASES, [json.loads(line)["prompt"] for line in (ROOT / "bench" / "prompts.jsonl").read_text().splitlines()]), ["low", "medium"])
    most = lambda ones: sum(8448 * 7.5e-6 + len(c["prompt"]) / 2 * 1.5e-6 for c in ones)  # 2 characters a token, on the high side
    assert most(planned[:5]) < 0.35 and most(planned) < 3


# The mark

def test_all_10_long_questions_ask_for_a_last_line_and_only_that_line_counts():
    assert len(LONG) == 10
    for case in LONG:
        label = case["prompt"].rsplit("end with `", 1)[1].split(":")[0]
        value = case["must_contain"]
        assert right(case, f"Working.\n{label}: {value}") and right(case, f"**`{label}`: {value}**") and right(case, f"**{label}:** `{value}`.")
        assert not right(case, f"{value} is one candidate.\n{label}: 7")
        assert not right(case, f"{label}: {value}\nWait, no.\n{label}: 7")
        assert not right(case, f"{label}: {value}9") and not right(case, value) and not right(case, "") and not right(case, None)


def test_a_thousands_comma_is_no_mistake_and_a_short_question_is_marked_as_the_benchmark_does():
    case = next(c for c in LONG if c["must_contain"] == "11649")
    assert right(case, "TOTAL_UNITS: 11,649")
    assert right(case, "**TOTAL_UNITS: $11649$**")
    assert right(CASES[1], "It is 429.") and not right(CASES[1], "It is 500.")


def parts(case):
    label = case["prompt"].rsplit("end with `", 1)[1].split(":")[0]
    return label, case["must_contain"], str(int(case["must_contain"]) + 1) if case["must_contain"].isdigit() else "POL-0999"


@pytest.mark.parametrize("write", [
    lambda k, v: f"{k} = {v}",
    lambda k, v: f"**{k}** = **{v}**",
    lambda k, v: f"{k}: \\boxed{{{v}}}",
    lambda k, v: f"$\\boxed{{{k}: {v}}}$",
    lambda k, v: f"{k.lower()}: {v}",
    lambda k, v: f"- **{k.capitalize()}:** {v}",
    lambda k, v: k.replace("_", "\\_") + f": {v}",
    lambda k, v: f"$\\text{{{k}}}: {v}$",
    lambda k, v: k.replace("_", " ") + f": {v}",
    lambda k, v: f'{k}: "{v}"',
    lambda k, v: f"{k}: '{v}'",
    lambda k, v: f"{k}: “{v}”",
    lambda k, v: f'{{"{k}": "{v}"}}',
    lambda k, v: f"{k}: [{v}]",
    lambda k, v: f"{k}: <{v}>",
    lambda k, v: f"{k}: _{v}_",
    lambda k, v: f"{k}: {v}" + (".0" if v.isdigit() else ""),
    lambda k, v: f"{k}: " + (f"{int(v):,}.00" if v.isdigit() else v),
    lambda k, v: f"{k}:\n{v}",
    lambda k, v: f"{k}: {v} units (18 stages)",
    lambda k, v: f"{k}: {v}\n\nThe line `{k}: <integer>` was asked for." if v.isdigit() else f"{k}: {v}, priority 300",
])
def test_the_same_line_written_another_way_is_right_and_with_another_value_wrong(write):
    for case in LONG:
        label, value, other = parts(case)
        assert right(case, "Working.\n" + write(label, value)), write(label, value)
        assert not right(case, f"{value} was tried.\n" + write(label, other)), write(label, other)
        assert not right(case, f"{label}: {value}\nWait, no.\n" + write(label, other)), write(label, other)


@pytest.mark.parametrize("write", [
    lambda v, o: f"{v} or {o}",
    lambda v, o: f"**{v}** or **{o}**",
    lambda v, o: f"{v} (or {o})",
    lambda v, o: f"{v}, or maybe {o}",
    lambda v, o: f"{v}. Or {o}",
    lambda v, o: f"{v} units or {o} units",
    lambda v, o: f"\\boxed{{{v}}} or \\boxed{{{o}}}",
    lambda v, o: f"{v}/{o}",
    lambda v, o: f"{v}, {o}",
    lambda v, o: f"{v} and {o}",
    lambda v, o: f"{v} to {o}",
    lambda v, o: f"{v}-{o}",
    lambda v, o: f"{v} – {o}",
])
def test_a_last_line_with_2_values_picks_neither(write):
    for case in LONG:
        label, value, other = parts(case)
        assert not right(case, f"{label}: {write(value, other)}") and not right(case, f"{label}: {write(other, value)}")


def test_an_answer_that_stops_before_its_value_is_not_right():
    for case in LONG:
        label, value, _ = parts(case)
        for text in (f"The total is {value}\n{label}", f"{label}: {value}\n{label}:", f"{label}: {value[:-1]}", f"{label}: -{value}",
                     f"{label}: {value}.7", f"so the {label.lower()}: {value}"):
            assert not right(case, text), text
