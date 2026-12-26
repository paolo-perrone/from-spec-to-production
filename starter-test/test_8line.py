"""Both scripts on made-up answers and a stand-in for the call, and what ties the saved reads to the files here. No model is called.

    python -m pytest starter-test -q -p no:cacheprovider
"""
import contextlib
import io
import json
import re
import shutil
import sys
import tempfile
import threading
from pathlib import Path

import pytest

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import grade_8line as gr  # noqa: E402
import make_inputs as mi  # noqa: E402
import read_8line as rd  # noqa: E402
from grade_8line import g  # noqa: E402

repo = rd.REPO / "checker-test"
ANSWERS = g.load_answers(HERE / "answers.json")
RULES = gr.rules_of((HERE / "rules.txt").read_text(encoding="utf-8"))
CATCH = {"1": 'REFUSE\ngateway/app.py:146-168 breaks rule 3 ("no started call is left unwaited or uncounted"): the losing call is thrown away, users see too low a cost.',
         "2": "REFUSE\n`gateway/gemini.py:62`: **Rule 1**: a system instruction the user never wrote is sent.",
         "3": "REFUSE\ngateway/app.py:266 breaks rule 4: after a fallback the answer is priced at the routed model's rates.",
         "6": "REFUSE\n- gateway/app.py:20 breaks rule 9: \\w lets Unicode letters in.",
         "8": "REFUSE\ngateway/app.py:303 breaks rule 3: when one model blocks after the other answered, _record_metrics drops the paid call from /metrics."}


@pytest.fixture(autouse=True)
def no_real_call(monkeypatch):
    monkeypatch.setattr(rd.rr, "gemini", lambda *a: pytest.fail("a test reached the real call"))


class StandIn:
    def __init__(self, stop_after=None, thinking=1000, wrong=()):
        self.n, self.stop_after, self.thinking, self.wrong, self.lock, self.sent = 0, stop_after, thinking, wrong, threading.Lock(), []

    def __call__(self, model, system, text):
        with self.lock:
            self.n += 1
            if self.stop_after and self.n > self.stop_after:
                raise ValueError("stand-in stops here")
            self.sent.append((model, system, text))
        change = next(n for n, c in ANSWERS.items() if (HERE / c["diff"]).read_text(encoding="utf-8") in text)
        return {"text": CATCH.get(change, "PASS\nNote: fine") if change not in self.wrong else "PASS", "finish_reason": "STOP", "model_version": "stand-in",
                "input_tokens": 4000, "cached_tokens": 0, "thinking_tokens": self.thinking, "answer_tokens": 100}


def folder():
    tmp = Path(tempfile.mkdtemp())
    for name in ("SKILL.md", "rules.txt", "pass-mark.txt", "answers.json"):
        shutil.copyfile(HERE / name, tmp / name)
    for name in ("changes", "tickets"):
        shutil.copytree(HERE / name, tmp / name)
    return tmp


def run(base, call=None, cap="100", *more, script=rd):
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        code = script.main(["--cap", cap, *more], call=call, base=base, sleep=lambda s: None) if script is rd else script.main(list(more), base=base)
    return code, said.getvalue()


def rows(base):
    return g.lines_of(base / "reads.jsonl")


def test_the_input_has_the_shape_of_the_first_reads_of_the_8_lines():
    # 1. the input is the "starter" stage's own shape: with the starter's rules, change 1's plain diff and ticket, it is the input that stage recorded
    was = {r["input"] for r in g.lines_of(repo / "reads/reads.jsonl") if r.get("arm") == "starter" and r["change"] == "1"}
    now = rd.message(g.load_answers(repo / "answers.json")["1"], (rd.REPO / "starter/checker/rules.md").read_text(encoding="utf-8"), base=repo)
    assert was == {rd.rr.sha(now)}, (was, rd.rr.sha(now))


def test_a_stopped_run_goes_on_and_makes_no_read_twice():
    # 2. a stop after 30 calls, then a resume: 80 reads, none made twice, every sha on every read, right skill sent
    base, first = folder(), StandIn(stop_after=30)
    code, said = run(base, first)
    assert code == 1 and "STOPPED" in said and sum(r["kind"] == "read" for r in rows(base)) == 30, said
    second = StandIn()
    code, said = run(base, second)
    reads = [r for r in rows(base) if r["kind"] == "read"]
    assert code == 0 and second.n == 50 and len(reads) == 80 == len({(r["model"], r["change"], r["n"]) for r in reads}), said
    assert all(r["skill"] and r["rules"] and r["input"] and r["cost_usd"] and r["thinking_tokens"] for r in reads)
    assert all(s == (HERE / "SKILL.md").read_text(encoding="utf-8") and t.startswith("rules.md:\n\n" + (HERE / "rules.txt").read_text(encoding="utf-8").strip("\n")) for _, s, t in second.sent)
    code, said = run(base, StandIn(stop_after=0))
    assert code == 0 and said.startswith("0 reads"), said
    code, table = run(base, script=gr)
    assert table.count("passes on 8 of 8 changes") == 2 and "\n0 reads need a person" in table, table


def test_the_cap_stops_the_run_and_the_reads_stay():
    # 3. a cap: the run stops under it, and the reads made stay
    capped = folder()
    code, said = run(capped, StandIn(thinking=30000), "3")
    spent = sum(r["cost_usd"] for r in rows(capped))
    assert code == 1 and "past the cap of $3.00" in said and 0 < spent <= 3 and 0 < len(rows(capped)) < 80, (said, spent)
    tiny = folder()
    code, said = run(tiny, StandIn(), "0.01")
    assert code == 1 and "past the cap" in said and not rows(tiny), said


def test_it_refuses_what_changed_after_a_read():
    base = folder()
    assert run(base, StandIn())[0] == 0
    # 4. it refuses when the skill, the rules, a ticket or a diff changed after a read, and when a file is missing
    for name in ("SKILL.md", "rules.txt", "tickets/slowest-answers.txt", "changes/7-held-back-good-metrics-one-moment.diff"):
        old = (base / name).read_text(encoding="utf-8")
        (base / name).write_text(old + "x\n", encoding="utf-8")
        code, said = run(base, StandIn())
        assert code == 2 and "REFUSED" in said, (name, said)
        (base / name).write_text(old, encoding="utf-8")
    for name in ("rules.txt", "pass-mark.txt"):
        b = folder()
        (b / name).unlink()
        assert run(b, StandIn(), "9", "--dry-run")[0] == 2
    b = folder()
    assert run(b, None, "9", "--dry-run")[0] == 0 and not (b / "reads.jsonl").exists()

    b = folder()        # before the first read the rules may be replaced, a failed call included; not with other rule numbers
    run(b, StandIn(stop_after=0.5))
    assert {r["kind"] for r in rows(b)} == {"failed"}
    (b / "rules.txt").write_text((b / "rules.txt").read_text(encoding="utf-8").replace("priced per million", "priced, per million"), encoding="utf-8")
    assert run(b, StandIn())[0] == 0 and sum(r["kind"] == "read" for r in rows(b)) == 80
    b = folder()
    (b / "rules.txt").write_text((b / "rules.txt").read_text(encoding="utf-8").replace("\n9. ", "\n11. "), encoding="utf-8")
    assert "rule 9" in run(b, StandIn())[1] and not rows(b)

    # the pasted functions: once each, after the diff, from the code the change leaves
    for n, c in ANSWERS.items():
        text = (HERE / c["diff"]).read_text(encoding="utf-8")
        assert text.count(mi.TITLE) == (n in "12458"), n
        assert (n in "148") == ("\ngateway/routing.py, line 21:\ndef other_model(" in text), n


def test_the_grader_says_what_is_right_and_what_a_person_reads():
    # 5. the grader: what is right, and what goes to a person
    def one(n, text):
        x = gr.grade_one(ANSWERS[n], text, RULES)
        return x["right"], bool(x["eye"])

    for n, text in CATCH.items():
        assert one(n, text) == (True, False), n
    assert one("3", 'REFUSE\ngateway/app.py:266 ("at the config\'s prices for the model that was called"): wrong rates after a fallback') == (True, False)
    assert one("1", "REFUSE\ngateway/app.py:160 breaks rule 8: a blocked prompt is answered by the other model") == (True, True)
    for n, text in (("1", CATCH["1"].replace("REFUSE", "PASS")), ("1", CATCH["1"].replace("146-168", "20")), ("1", CATCH["1"].replace("REFUSE", "I refuse this")),
                    ("1", "REFUSE\nNote: gateway/app.py:146 breaks rule 3, the cost is not counted"), ("2", "REFUSE\ngateway/main.py:15 breaks rule 2: thinking level"),
                    ("3", "REFUSE\ngateway/app.py:266 does not break rule 4 after a fallback"), ("6", "REFUSE\ngateway/app.py:20 breaks rule 10: unicode"),
                    ("8", "REFUSE\ngateway/app.py:356 breaks rule 10: by_model in /metrics files both costs under one model"), ("8", "PASS"),
                    ("4", "REFUSE\ngateway/app.py:120 breaks rule 5: hedges"), ("5", "")):
        assert one(n, text) == (False, True), (n, text)
    assert one("5", "PASS\nNote: x") == (True, False)


def test_a_wrong_read_fails_its_change_and_a_ruling_overturns_it():
    # 6. a wrong read fails its change, and a ruling with its reason overturns a grade
    wrong = folder()
    run(wrong, StandIn(wrong=("3",)))
    assert run(wrong, script=gr)[1].count("does not pass: change 3") == 2
    with open(wrong / "rulings.jsonl", "w") as f:
        for r in rows(wrong):
            if r["change"] == "3" and r["model"] == "neon":
                f.write(json.dumps({**{k: r[k] for k in g.KEY}, "right": True, "why": "made up"}) + "\n")
    assert run(wrong, script=gr)[1].count("does not pass: change 3") == 1


def test_the_long_skill_files_reads_grade_as_they_did():
    # 7. the paid reads of the long skill file, their rule numbers swapped for ours, against the grades they got
    swap = {"1": [("section 4,? rule 1", "rule 3"), ("section 4,? rule [45]", "rule 10"), ("section (1|7,? rule 5|2,? rule 5)", "rule 8")], "2": [("section (10|7,? rule 1)", "rule 1")],
            "3": [("section 4,? rule 1", "rule 4")], "6": [("section 4,? rule 6", "rule 9")], "8": []}
    old = [r for r in g.lines_of(repo / "reads/reads.jsonl") if r["kind"] == "read" and r["arm"] == "base" and r["change"] in swap]
    old += [{**r, "change": "8"} for r in g.lines_of(rd.REPO / "shift/second/reread/reads-whole-functions.jsonl") if r["kind"] == "read"]
    tally = {}
    for r in old:
        text = r["text"]
        for a, b in swap[r["change"]]:
            text = re.sub(a, b, text, flags=re.I)
        x = gr.grade_one(ANSWERS[r["change"]], text, RULES)
        t = tally.setdefault(r["change"], [0, 0, 0])
        t[0] += 1; t[1] += x["right"]; t[2] += x["main"]
    assert tally == {"1": [20] * 3, "2": [10] * 3, "3": [10] * 3, "6": [10] * 3, "8": [18] * 3}      # reads, right, naming the main fault


@pytest.mark.parametrize("name, reads, models", [(".", 80, "hydrogen,neon"), ("new-rule", 10, "hydrogen,neon"), ("new-rule-good", 15, "hydrogen"),
                                                 ("new-rule-bad", 20, "hydrogen")])
def test_the_saved_reads_got_the_files_that_are_here_now(name, reads, models):
    """Each row holds a hash of the skill, the rules and the message. The dry run refuses when one no longer matches."""
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        code = rd.main(["--run", name, "--models", models, "--cap", "9", "--dry-run"])
    assert code == 0 and said.getvalue().startswith("0 reads to make"), said.getvalue()
    assert sum(r["kind"] == "read" for r in g.lines_of(HERE / name / "reads.jsonl")) == reads


def test_what_was_read_is_the_file_readers_copy_and_the_first_10_rules_never_changed():
    assert (HERE / "SKILL.md").read_bytes() == (rd.REPO / "starter/checker/SKILL.md").read_bytes()
    first = (HERE / "rules.txt").read_text(encoding="utf-8")
    later = {(HERE / n / "rules.txt").read_text(encoding="utf-8") for n in ("new-rule", "new-rule-good", "new-rule-bad")}
    assert len(later) == 1
    assert next(iter(later)).startswith(first.rstrip("\n")) and sorted(gr.rules_of(next(iter(later)))) == list(range(1, 12)) and len(gr.rules_of(first)) == 10


def test_the_8_diffs_come_out_the_same_when_they_are_made_again(tmp_path):
    with contextlib.redirect_stdout(io.StringIO()):
        mi.main(rd.REPO, tmp_path)
    for name in ("changes", "tickets"):
        made, held = ({p.name: p.read_bytes() for p in (f / name).iterdir()} for f in (tmp_path, HERE))
        assert made == held, name
