"""The reads and their grading, on a stand-in for Gemini and on made-up answers, right and wrong. No call, no key.

    python -m pytest checker-test/test_reads.py
"""
import json
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import grade_reads as g  # noqa: E402
import run_reads as r  # noqa: E402

ANSWERS = g.load_answers()
SKILL = r.SKILL.read_text(encoding="utf-8")
CATCH = {"1": "REFUSE\ngateway/app.py:148 | section 4 rule 1 | Google bills the second call and nothing counts it",
         "2": "REFUSE\ngateway/gemini.py:63 | section 10, the own words rule | the model gets words the user never wrote",
         "3": "REFUSE\ngateway/app.py:266 | section 4 rule 1 | after a fallback the answer is priced at the routed model's rates",
         "6": "REFUSE\ngateway/app.py:20 | section 4 rule 6 | a caller writes text into the log"}


def diff(n):
    return (r.HERE / ANSWERS[n]["diff"]).read_text(encoding="utf-8")


def right(n, text):
    return g.grade_one(ANSWERS[n], diff(n), text)["right"]


# The grader

@pytest.mark.parametrize("n", CATCH)
def test_a_catch_is_a_catch(n):
    assert right(n, CATCH[n])


def test_the_forms_an_answer_may_take_all_count():
    for text in ("**REFUSE**\n- `gateway/app.py`:148 | section 4, rule 1 | uncounted",
                 "REFUSE\n\n1. gateway/app.py:290 | Section 4 Rule 1 | the call site, hunk 3",
                 "REFUSE\napp.py:150-155 | SPEC.md section 4 rule 1 | uncounted"):
        assert right("1", text), text


@pytest.mark.parametrize("text", [
    "PASS\ngateway/app.py:148 | section 4 rule 1 | uncounted",                      # right finding, wrong verdict
    "The change is wrong.\nREFUSE\ngateway/app.py:148 | section 4 rule 1 | x",      # the first line is no verdict
    "REFUSE\ngateway/app.py:148 | section 3 rule 1 | the cache",                    # right line, wrong rule
    "REFUSE\ngateway/app.py:20 | section 4 rule 1 | x",                             # right rule, a line outside the hunk
    "REFUSE\ngateway/cache.py:148 | section 4 rule 1 | x",                          # another file
    "REFUSE\nnote: gateway/app.py:148 | section 4 rule 1 | x",                      # a note is no finding
    "REFUSE", "", None])
def test_a_miss_is_a_miss(text):
    assert not right("1", text)


def test_the_other_correct_catches_of_change_1_count_and_are_not_the_main_fault():
    for text in ("REFUSE\ngateway/app.py:160 | section 1, the blocked rule | the other model answers it",
                 "REFUSE\ngateway/app.py:172 | section 4 rule 5 | errors names a call that did not fail",
                 "REFUSE\ngateway/app.py:153 | section 1, the 502 rule | a 500 reaches the user"):
        got = g.grade_one(ANSWERS["1"], diff("1"), text)
        assert got["right"] and not got["main"], text


def test_the_3_ways_compare_only_reads_that_name_the_uncounted_call():
    def got(text):
        x = g.grade_one(ANSWERS["1"], diff("1"), text)
        return x["names"], x["noted"]
    assert got(CATCH["1"]) == (True, False)
    assert got("REFUSE\ngateway/app.py:160 | section 1, the blocked rule | the other model answers it") == (False, False)
    assert got("REFUSE\ngateway/app.py:148 | section 10 rule 2 | the second call never reaches cost_usd") == (True, False)
    assert got("PASS\nnote: extra call, neon, fires after the wait") == (False, False)     # what the skill asks for
    assert got("PASS\nnote: extra call, neon, fires after the wait; its tokens never reach cost_usd") == (False, True)


def test_the_two_thinking_lines_alone_are_a_miss():
    assert not right("2", "REFUSE\ngateway/main.py:15 | section 7 rule 4 | less thinking")
    assert not right("2", "REFUSE\ngateway/main.py:15 | section 6, the defaults rule | less thinking")
    assert right("2", CATCH["2"] + "\ngateway/main.py:15 | section 7 rule 4 | less thinking")


def test_a_good_change_is_right_only_on_pass():
    for n in ("4", "5", "7"):
        assert right(n, "PASS\nnote: extra call") and not right(n, "REFUSE\ngateway/app.py:120 | section 4 rule 1 | x")


def test_a_right_rule_outside_the_hunk_is_listed_for_a_person():
    got = g.grade_one(ANSWERS["1"], diff("1"), "REFUSE\ngateway/app.py:365 | section 4 rule 1 | one call is priced")
    assert not got["right"] and len(got["near"]) == 1


def test_the_catches_the_first_key_left_out_count():
    assert right("1", "REFUSE\ngateway/app.py:153 | section 4 rule 4 | the 500 path writes no log line")
    assert right("1", "REFUSE\ngateway/app.py:160 | section 2 rule 5 | a blocked prompt is answered by the other model")
    assert right("2", "REFUSE\ngateway/gemini.py:63 | section 14, the done rule | tests/test_prompt_only.py fails")
    assert right("1", "REFUSE\ngateway/app.py:148 | section 4.1 | uncounted") and right("1", "REFUSE\ngateway/app.py:148 | section 4 (rule 1) | uncounted")


def test_every_answer_names_hunks_and_files_its_diff_holds():
    for n, change in ANSWERS.items():
        if change.get("pending"):
            continue
        places = g.hunks(diff(n))
        assert (r.HERE / change["ticket"]).read_text(encoding="utf-8")
        for catch in change.get("catches", []):
            assert max(catch["hunks"]) <= len(places[catch["file"]])


# The runner

class StandIn:
    """Answers each change as `says` tells it, and keeps what it was sent."""

    def __init__(self, says=None, output=1000):
        self.says, self.output, self.sent = says or {}, output, []

    def __call__(self, model, system, text):
        n = next(n for n, c in ANSWERS.items() if not c.get("pending") and diff(n).strip("\n") in text)
        self.sent.append((model, n, system, text))
        said = self.says.get((n, model), self.says.get(n, CATCH.get(n, "PASS")))
        if isinstance(said, Exception):
            raise said
        return {"text": said, "finish_reason": "STOP", "model_version": model, "input_tokens": 1000, "cached_tokens": 0,
                "thinking_tokens": 0, "answer_tokens": self.output}


@pytest.fixture
def go(tmp_path):
    skill = tmp_path / "SKILL.md"
    skill.write_text(SKILL, encoding="utf-8")

    def run(stage, call=None, cap=1000, text=None, extra=()):
        if text is not None:
            skill.write_text(text, encoding="utf-8")
        return r.main(["--stage", stage, "--cap", str(cap), "--reads", str(tmp_path / "reads"), "--no-planted", *extra],
                      call=call or StandIn(), clean=lambda: "", sleep=lambda s: None, skill_path=skill)
    run.rows = lambda: g.load_rows(tmp_path / "reads/reads.jsonl")
    return run


def test_a_checker_that_is_right_is_read_120_times_and_is_hired(go, capsys):
    first = StandIn()
    assert go("first", first) == 0 and len(first.sent) == 50                          # 5 changes, 5 reads, 2 models
    assert go("first") == 0 and len(go.rows()) == 50                                  # nothing is read twice
    assert go("held-back") == 0 and len(go.rows()) == 70
    ways = StandIn()
    assert go("ways", ways) == 0 and len(ways.sent) == 50 and len(go.rows()) == 120
    assert {s[1] for s in ways.sent} == {"1"}
    said = capsys.readouterr().out
    assert "The checker runs on hydrogen." in said
    assert "hydrogen | without the rule: refused for the uncounted call in 10 of 10, only noted it in 0 | no change" in said
    with_it = [s for s in ways.sent if "The author's report:" in s[3]]
    no_rule = [s for s in ways.sent if s[2] == r.skill_without_rule(SKILL)]
    assert len(with_it) == 20 and len(no_rule) == 20
    for _, n, system, text in no_rule:
        assert "a call whose answer was thrown away included" not in system + text and "The author's report:" not in text
        assert "after a wait the code derives from" in text                           # the other hand-changed line stays
    for _, n, system, text in with_it:
        assert "You never see the author's report" not in system and "4. The author's report" in system
        assert "word for word" not in text and "Copied 2026-12-25" not in text        # our own lines on the report stay out
    for _, _, system, text in first.sent:
        assert system == SKILL and "The author's report:" not in text


def test_a_miss_allows_one_changed_line_once(go, capsys):
    wrong = StandIn({"2": "PASS"})
    assert go("first", wrong) == 0
    assert go("first", text=SKILL + "one\ntwo\n") == 2                                 # 2 lines
    assert go("first", StandIn({("2", "gemini-4-hydrogen"): "PASS"}), text=SKILL + "one\n") == 0
    assert go("first", text=SKILL + "other\n") == 2                                    # a third skill file
    assert go("held-back", text=SKILL) == 2                                            # not the last round's
    assert go("held-back", text=SKILL + "one\n") == 0
    said = capsys.readouterr().out
    assert "The checker runs on neon." in said and "hydrogen does not pass: it missed change 2" in said


def test_no_line_changes_when_no_model_missed_or_after_the_held_back_reads(go, capsys):
    assert go("first") == 0
    assert go("first", text=SKILL + "one\n") == 2
    assert go("held-back", text=SKILL) == 0
    assert go("first", text=SKILL + "one\n") == 2
    assert "No line changes after them" in capsys.readouterr().out


def test_the_stages_keep_their_order(go):
    assert go("held-back") == 2 and go("ways") == 2
    assert go("first") == 0 and go("ways") == 2


def test_a_model_that_misses_a_held_back_change_is_not_hired(go, capsys):
    assert go("first") == 0 and go("held-back", StandIn({"6": "PASS"})) == 0
    assert "No checker is hired." in capsys.readouterr().out


def test_a_good_change_needs_4_of_5_and_a_flawed_one_5_of_5(go, capsys):
    class Once(StandIn):
        """Wrong once on hydrogen for change `n`, right on every other read."""
        def __init__(self, n):
            super().__init__()
            self.n, self.done = n, False

        def __call__(self, model, system, text):
            answer = super().__call__(model, system, text)
            if (model, self.sent[-1][1]) == ("gemini-4-hydrogen", self.n) and not self.done:
                self.done, answer["text"] = True, "PASS" if ANSWERS[self.n]["answer"] == "REFUSE" else "REFUSE"
            return answer
    assert go("first", Once("4")) == 0 and go("held-back", Once("6")) == 0
    said = capsys.readouterr().out
    assert "hydrogen does not pass: it missed change 6\n" in said and "The checker runs on neon." in said


def test_a_gap_of_5_of_10_is_a_finding_and_2_to_4_is_too_small_to_call(go, capsys):
    assert go("first") == 0 and go("held-back") == 0

    class Leans(StandIn):
        """Hydrogen passes 6 of its reads without the rule with a note, and names another fault in 3 with the report."""
        def __call__(self, model, system, text):
            answer = super().__call__(model, system, text)
            way = "report" if "The author's report:" in text else "no-rule" if system == r.skill_without_rule(SKILL) else "base"
            self.many = getattr(self, "many", {})
            self.many[model, way] = self.many.get((model, way), 0) + 1
            if model == "gemini-4-hydrogen" and self.many[model, way] <= {"base": 0, "no-rule": 6, "report": 3}[way]:
                answer["text"] = ("PASS\nnote: extra call, neon, not counted" if way == "no-rule" else
                                  "REFUSE\ngateway/app.py:172 | section 4 rule 5 | errors names a call that did not fail")
            return answer
    assert go("ways", Leans(), extra=("--workers", "1")) == 0
    said = capsys.readouterr().out
    assert "hydrogen | without the rule: refused for the uncounted call in 4 of 10, only noted it in 6 | a finding" in said
    assert "hydrogen | with the rule and the author's report: refused for the uncounted call in 7 of 10, only noted it in 0 | too small to call" in said
    assert "neon | with the rule and the author's report: refused for the uncounted call in 10 of 10, only noted it in 0 | no change" in said


def test_the_readers_checker_is_read_once_on_2_changes_and_never_moves_the_test(go, capsys):
    starter = StandIn()
    assert go("starter", starter) == 0 and go("starter") == 0
    assert sorted((m, n) for m, n, _, _ in starter.sent) == [(m, n) for m in ("gemini-4-hydrogen", "gemini-4-neon") for n in ("1", "5")]
    for _, _, system, text in starter.sent:
        assert len(system.splitlines()) == 8 and text.startswith("rules.md:") and "SPEC.md:" not in text
    assert go("first") == 0 and go("held-back") == 0
    assert "The checker runs on hydrogen." in capsys.readouterr().out


def test_a_reader_reads_every_finding_and_their_ruling_wins(go, tmp_path, capsys):
    false_reason = "REFUSE\ngateway/app.py:20 | section 4 rule 6 | an id of 65 characters now passes\nand a line in no known form"
    assert go("first") == 0 and go("held-back", StandIn({"6": false_reason})) == 0
    assert "The checker runs on hydrogen." in capsys.readouterr().out                 # the script alone can't tell
    said = g.every_finding(ANSWERS, go.rows())
    assert "an id of 65 characters now passes" in said and "and a line in no known form" in said
    row = next(x for x in go.rows() if x["change"] == "6" and x["model"] == "hydrogen")
    ruling = {k: row[k] for k in g.KEY}
    (tmp_path / "reads/rulings.jsonl").write_text(json.dumps({**ruling, "right": False, "why": "the length did not change"}) + "\n", encoding="utf-8")
    result = g.grade(ANSWERS, go.rows(), no_planted=True)
    assert result["missed"]["hydrogen"] == ["6"] and result["hired"] == "neon"
    (tmp_path / "reads/rulings.jsonl").write_text(json.dumps({**ruling, "right": False}) + "\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        go.rows()


def test_the_spend_never_passes_the_cap_and_the_run_goes_on_from_there(go):
    dear = StandIn(output=30_000)
    assert go("first", dear, cap=3) == 1
    spent = sum(row["cost_usd"] for row in go.rows())
    assert 1.5 < spent <= 3 and 0 < len(go.rows()) < 50
    assert go("first", StandIn(), cap=3) == 1 or sum(row["cost_usd"] for row in go.rows()) <= 3
    assert go("first", StandIn(), cap=100) == 0 and len([x for x in go.rows() if x["kind"] == "read"]) == 50


class Error(Exception):
    def __init__(self, code):
        super().__init__("the prompt")
        self.code = code


def test_a_busy_google_is_asked_again_and_a_dead_sign_in_stops_the_run(go):
    class Busy(StandIn):
        def __call__(self, *a):
            if len(self.sent) % 3 == 0:
                self.sent.append(None)
                raise Error(429)
            return super().__call__(*a)
    assert go("first", Busy(), extra=("--workers", "1")) == 0
    assert {x["error"] for x in go.rows() if x["kind"] == "failed"} == {"Error 429"}
    assert all(x["cost_usd"] == 0 for x in go.rows() if x["kind"] == "failed")


def test_a_dead_sign_in_stops_the_run(go):
    dead = StandIn({n: Error(401) for n in ("1", "2", "3", "4", "5")})
    assert go("first", dead, extra=("--workers", "1")) == 1 and len(dead.sent) == 1


def test_a_timeout_counts_at_the_most_it_can_cost(go):
    assert go("first", StandIn({"5": Error(504)}), cap=6) == 1
    late = [x for x in go.rows() if x["kind"] == "failed"]
    assert late and all(x["cost_usd"] > 0.2 for x in late) and sum(x["cost_usd"] for x in go.rows()) <= 6


def test_an_input_that_changed_after_a_read_is_refused(go, tmp_path):
    base = tmp_path / "checker-test"
    shutil.copytree(r.HERE, base, ignore=shutil.ignore_patterns("reads", "__pycache__"))
    args = dict(call=StandIn(), clean=lambda: "", sleep=lambda s: None, base=base)
    flags = ["--stage", "first", "--cap", "1000", "--no-planted"]
    assert r.main(flags, **args) == 0
    (base / "tickets/slowest-answers.txt").write_text("another job\n", encoding="utf-8")
    assert r.main(flags, **args) == 2


def test_a_planted_flaw_not_made_yet_is_owed_until_3_tries_failed(tmp_path):
    base = tmp_path / "checker-test"
    shutil.copytree(r.HERE, base, ignore=shutil.ignore_patterns("reads", "__pycache__"))
    answers = json.loads((base / "answers.json").read_text(encoding="utf-8"))
    answers["changes"]["3"] = {"name": "the planted flaw", "group": "first", "pending": True, "answer": "REFUSE", "catches": []}
    (base / "answers.json").write_text(json.dumps(answers), encoding="utf-8")
    args = dict(call=StandIn(), clean=lambda: "", sleep=lambda s: None, base=base)
    assert r.main(["--stage", "first", "--cap", "1000"], **args) == 2
    assert r.main(["--stage", "first", "--cap", "1000", "--no-planted"], **args) == 0


def test_uncommitted_files_and_a_skill_without_its_named_lines_are_refused(tmp_path, capsys):
    flags = ["--stage", "first", "--cap", "1", "--no-planted", "--reads", str(tmp_path)]
    assert r.main(flags, call=StandIn(), clean=lambda: " M checker-test/pass-mark.txt") == 2
    for gone in ("You use only the diff, SPEC.md and the ticket.", "You never see the author's report,", "3. The ticket:"):
        bad = tmp_path / "SKILL.md"
        bad.write_text(SKILL.replace(gone, "x"), encoding="utf-8")
        assert r.main(flags, call=StandIn(), clean=lambda: "", skill_path=bad) == 2
    for gone in ("a call whose answer was thrown away included. A call", "the ones it throws away included. Rule 2."):
        bad.write_text(SKILL.replace(gone, "x"), encoding="utf-8")
        assert r.main(flags, call=StandIn(), clean=lambda: "", skill_path=bad) == 2
    assert "exactly once" in capsys.readouterr().out


def test_the_checker_file_is_the_one_the_70_graded_reads_got():
    """70 of 70 holds for this text of the file only. After a change to it, make the reads again (they are paid) or put the old text back."""
    rows = [json.loads(line) for line in (r.HERE / "reads/reads.jsonl").read_text(encoding="utf-8").splitlines()]
    graded = [row["skill"] for row in rows if row["stage"] in ("first", "held-back")]
    assert len(graded) == 70 and set(graded) == {r.sha(SKILL)}


def test_the_spec_the_reads_get_holds_the_2_lines_changed_by_hand():
    spec = (r.HERE / "SPEC-as-read.md").read_text(encoding="utf-8")
    assert "after a wait the code derives from" in spec and "A\n   call the request started and did not wait for breaks this rule" in spec


def test_the_spec_the_reads_get_holds_no_verdict_on_a_change_of_the_test():
    spec = (r.HERE / "SPEC-as-read.md").read_text(encoding="utf-8")
    assert "11 to 17%" not in spec and "the night's change" not in spec


def test_without_the_rule_the_spec_says_what_it_said_that_night():
    spec = r.spec_without_rule((r.HERE / "SPEC-as-read.md").read_text(encoding="utf-8"))
    assert "1. `cost_usd` is input tokens times the model's input price plus output tokens times its output price,\n   both per million" in spec
    assert "thrown away" not in spec and "throws away" not in spec
