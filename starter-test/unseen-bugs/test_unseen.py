"""Both scripts on made-up cases, made-up answers and a stand-in for the call, and what ties the saved reads to the files here. No model is called.

    python -m pytest starter-test/unseen-bugs -q -p no:cacheprovider
"""
import contextlib
import hashlib
import io
import json
import sys
import tempfile
import threading
from pathlib import Path

import pytest

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import grade_8line as old  # noqa: E402
import grade_unseen as gr  # noqa: E402
import read_unseen as rd  # noqa: E402
from read_unseen import g, rr  # noqa: E402

FAULT = {"file": "pkg/core.py", "lines": [40, 44], "what": "a closed socket goes back to the pool", "why_regex": "closed|reuse"}
CAUGHT = 'REFUSE\npkg/core.py:41 breaks "a closed connection is never handed out": a closed socket is reused, users get an error.'
SAYS = {"CAUGHT": CAUGHT, "NOTED": "PASS\nNote: `core.py`, line 47: a closed socket may go back to the pool.",
        "REFUSED FOR ANOTHER REASON": "REFUSE\npkg/core.py:41 breaks rule 2: the timeout is ignored.\nNote: pkg/core.py:42 may reuse a closed socket.",
        "MISSED": "PASS", "NO VERDICT": "I would refuse this.\npkg/core.py:41 a closed socket is reused"}


@pytest.fixture(autouse=True)
def no_real_call(monkeypatch):
    monkeypatch.setattr(rr, "gemini", lambda *a: pytest.fail("a test reached the real call"))


def folder():
    base, listed = Path(tempfile.mkdtemp()), []
    for name in ("SKILL.md", "pass-mark.txt"):
        (base / name).write_text((HERE / name).read_text(encoding="utf-8"), encoding="utf-8")
    for r in ("one", "two"):
        (base / ("rules-%s.txt" % r)).write_text("1. The rule of repo %s.\n" % r, encoding="utf-8")
        for kind in ("bad", "good"):
            name = "%s-%s-1" % (r, kind)
            (base / "cases" / name).mkdir(parents=True)
            (base / "cases" / name / "ticket.txt").write_text("Ticket for %s work in %s.\n" % ("pool" if kind == "bad" else "docs", r), encoding="utf-8")
            (base / "cases" / name / "change.diff").write_text("+++ b/pkg/core.py\n@@ -1 +40 @@\n+x = '%s %s'\n+\"\"\"```sh\n" % (r, "pool" if kind == "bad" else "docs"), encoding="utf-8")
            listed.append({"id": name, "repo": "owner/" + r, "kind": kind, "commit": "c0ffee", "url": "https://example.com", "answer": "REFUSE" if kind == "bad" else "PASS",
                           "ticket": "unseen/cases/%s/ticket.txt" % name, "diff": "unseen/cases/%s/change.diff" % name,
                           **({"fault": FAULT, "proof": "made up proof"} if kind == "bad" else {"good_evidence": "made up evidence"})})
    (base / "cases/index.json").write_text(json.dumps(listed), encoding="utf-8")
    return base


class StandIn:
    """Answers every read right, or by `says`: {(case kind and repo): text}. Stops with an error after `stop_after` calls."""

    def __init__(self, stop_after=None, thinking=1000, says=None):
        self.n, self.stop_after, self.thinking, self.says, self.lock, self.sent = 0, stop_after, thinking, says or {}, threading.Lock(), []

    def __call__(self, model, system, text):
        with self.lock:
            self.n += 1
            if self.stop_after is not None and self.n > self.stop_after:
                raise ValueError("stand-in stops here")
            self.sent.append((model, system, text))
        name = "%s-%s-1" % ("one" if "repo one" in text else "two", "bad" if "pool" in text else "good")
        return {"text": self.says.get(name, CAUGHT if "bad" in name else "PASS"), "finish_reason": "STOP", "model_version": "stand-in",
                "input_tokens": 4000, "cached_tokens": 0, "thinking_tokens": self.thinking, "answer_tokens": 100}


def run(base, call=None, cap="100", *more):
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        code = rd.main(["--cap", cap, *more], call=call, base=base, sleep=lambda s: None)
    return code, said.getvalue()


def table(base, *more):
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        code = gr.main(list(more), base=base)
    return code, said.getvalue()


def reads(base):
    return [r for r in g.lines_of(base / "reads.jsonl") if r["kind"] == "read"]


def index(at, change):
    """Rewrite the case list, and give back what it held."""
    path = at / "cases/index.json"
    held = path.read_text(encoding="utf-8")
    listed = json.loads(held)
    new = change(listed)
    path.write_text(json.dumps(new if isinstance(new, list) else listed), encoding="utf-8")
    return held


def test_each_read_gets_its_own_repos_rules_and_nothing_of_the_answer():
    # 1. what is sent: the skill, the case's own rules under the name rules.md, its ticket and its diff, and nothing else of the case
    base, first = folder(), StandIn(stop_after=17)
    code, said = run(base, first)
    assert code == 1 and "STOPPED" in said and len(reads(base)) == 17, said
    for _, system, text in first.sent:
        assert system == (HERE / "SKILL.md").read_text(encoding="utf-8")
        repo = "one" if "repo one" in text else "two"
        assert text.startswith("rules.md:\n\n1. The rule of repo %s.\n\nThe ticket:\n\nTicket for " % repo) and "work in %s.\n\nThe diff:\n\n````diff\n+++ b/pkg" % repo in text
        assert text.endswith("```sh\n````\n") and not any(w in text for w in ("c0ffee", "example.com", "made up", "bad-1", "good-1", "closed socket"))


def test_a_stopped_run_goes_on_and_makes_no_read_twice():
    # 2. resume: 4 cases x 2 models x 5 reads = 40, none twice, every mark in every row, then nothing left to pay for
    base = folder()
    assert run(base, StandIn(stop_after=17))[0] == 1
    second = StandIn()
    code, said = run(base, second)
    assert code == 0 and second.n == 23 and len(reads(base)) == 40 == len({(r["model"], r["change"], r["n"]) for r in reads(base)}), said
    assert all(r[k] for r in reads(base) for k in ("skill", "pass_mark", "rules", "ticket", "diff", "answer_key", "input", "repo", "cost_usd"))
    third = StandIn()
    code, said = run(base, third)
    assert code == 0 and third.n == 0 and ", 0 at" not in said and "0 reads to make" in said, said


def test_the_cap_stops_the_run_and_the_reads_stay():
    # 3. the cap
    capped = folder()
    code, said = run(capped, StandIn(thinking=30000), "2")
    spent = sum(r["cost_usd"] for r in g.lines_of(capped / "reads.jsonl"))
    assert code == 1 and "past the cap of $2.00" in said and 0 < spent <= 2 and 0 < len(reads(capped)) < 40, (said, spent)
    tiny, none = folder(), StandIn()
    code, said = run(tiny, none, "0.01")
    assert code == 1 and "past the cap" in said and none.n == 0, said


def test_it_refuses_what_changed_after_a_read():
    # 4. a file that changed after a read, or is missing, is refused, by name; before a read of that repo its rules may change
    base = folder()
    assert run(base, StandIn())[0] == 0
    changed = {"SKILL.md": "skill file", "pass-mark.txt": "pass mark", "rules-one.txt": "rules of case one-", "cases/two-bad-1/ticket.txt": "ticket of case two-bad-1",
               "cases/two-good-1/change.diff": "diff of case two-good-1"}
    for name, words in changed.items():
        held, calls = (base / name).read_text(encoding="utf-8"), StandIn()
        (base / name).write_text(held + "x\n", encoding="utf-8")
        code, said = run(base, calls)
        assert code == 2 and "REFUSED: the " + words in said and calls.n == 0, (name, said)
        if name not in ("SKILL.md", "pass-mark.txt"):
            assert table(base)[0] == 2
        (base / name).write_text(held, encoding="utf-8")

    for change, words in ((lambda x: x[0]["fault"].update(why_regex="anything"), "answer key of case one-bad-1"), (lambda x: x[1:], "no longer in")):
        held = index(base, change)
        code, said = run(base, StandIn())
        assert code == 2 and words in said, said
        (base / "cases/index.json").write_text(held, encoding="utf-8")
    assert run(base, StandIn())[0] == 0
    for name in ("rules-two.txt", "pass-mark.txt", "SKILL.md", "cases/one-bad-1/change.diff", "cases/index.json"):
        b = folder()
        (b / name).unlink()
        code, said = run(b, None, "9", "--dry-run")
        assert code == 2 and "missing or empty" in said, said
    for change in (lambda x: x[0].update(answer="PASS"), lambda x: x[0].pop("fault"), lambda x: x[0]["fault"].update(why_regex="("), lambda x: x[0]["fault"].update(why_regex="a|"),
                   lambda x: x[0]["fault"].update(lines=[9, 3]), lambda x: x[0]["fault"].update(file="other.py"), lambda x: x[1].update(id="one-bad-1"),
                   lambda x: x[2].update(repo="another/one"), lambda x: x[0].pop("ticket"), lambda x: x[0].update(fault=None)):
        b = folder()
        index(b, change)
        code, said = run(b, StandIn())
        assert code == 2 and "REFUSED" in said and not (b / "reads.jsonl").exists(), said
    b = folder()
    code, said = run(b, None, "9", "--dry-run")
    assert code == 0 and "10 cases, 100 reads" in said and "40 reads to make (hydrogen 20, neon 20)" in said and not (b / "reads.jsonl").exists(), said
    run(b, StandIn(stop_after=0))
    (b / "rules-one.txt").write_text("1. The rule of repo one, again.\n", encoding="utf-8")
    assert run(b, StandIn())[0] == 0 and len(reads(b)) == 40


def test_the_classes_and_a_persons_ruling():
    # 5. the classes
    BAD, GOOD = {"kind": "bad", "fault": FAULT}, {"kind": "good"}
    for kind, text in SAYS.items():
        got = gr.grade_one(BAD, text)
        assert got["class"] == kind and got["eye"], (kind, got)
    for text, kind in (("REFUSE\npkg/core.py:37 a closed socket is reused", "CAUGHT"), ("REFUSE\npkg/core.py:36 a closed socket is reused", "REFUSED FOR ANOTHER REASON"),
                       ("REFUSE\n**pkg/core.py:20-30, 47**: a closed socket is reused", "CAUGHT"), ("REFUSE\npkg/core.py:48 a closed socket is reused", "REFUSED FOR ANOTHER REASON"),
                       ("REFUSE\nother/core.py:41 a closed socket is reused", "REFUSED FOR ANOTHER REASON"), ("REFUSE\npkg/a.py:9 calls pkg/core.py:41, which will reuse it", "CAUGHT"),
                       ("REFUSE\n- pkg/core.py:41\n  Rule: 1\n  Loss: a closed socket", "CAUGHT"), ("REFUSE\npkg/core.py:41 slow\n\nNotes:\n- pkg/core.py:42 closed socket", "REFUSED FOR ANOTHER REASON"),
                       ("REFUSE\npkg/core.py:41 is slow\npkg/other.py:2 is closed", "REFUSED FOR ANOTHER REASON"), ("PASS\npkg/core.py:41 a closed socket is reused", "NOTED"),
                       ("PASS\nNote: a closed socket could be reused", "MISSED"), ("**PASS**", "MISSED"), ("", "NO VERDICT")):
        assert gr.grade_one(BAD, text)["class"] == kind, (kind, text, gr.grade_one(BAD, text))
    assert gr.grade_one(GOOD, "PASS") == {"class": "RIGHT", "eye": None}
    for text, finish, kind in (("PASS\nNote: x", "STOP", "RIGHT"), ("PASS", "MAX_TOKENS", "RIGHT"), ("REFUSE\npkg/core.py:41 x", "STOP", "REFUSED A GOOD CHANGE"), ("Fine", "STOP", "NO VERDICT")):
        got = gr.grade_one(GOOD, text, finish)
        assert got["class"] == kind and got["eye"], (text, got)

    mixed = folder()
    run(mixed, StandIn(says={"one-bad-1": SAYS["NOTED"], "two-bad-1": SAYS["REFUSED FOR ANOTHER REASON"], "two-good-1": "REFUSE\npkg/core.py:41 x"}))
    code, said = table(mixed)
    assert code == 0 and "30 reads must be read by a person" in said and said.count("the known fault: pkg/core.py:40-44") == 2 and "one-good-1 | owner" not in said, said
    rows = {tuple(l.split()[:2]): l.split()[2:] for l in said.split("ruled.")[0].splitlines() if l.startswith(("one-", "two-"))}
    assert rows["one-bad-1", "neon"] == ["5", "0", "5", "0", "0", "0"] and rows["two-bad-1", "hydrogen"] == ["5", "0", "0", "5", "0", "0"], rows
    assert rows["one-good-1", "neon"] == ["5", "5", "0", "0"] and rows["two-good-1", "neon"] == ["5", "0", "5", "0"], rows
    r = next(r for r in reads(mixed) if r["change"] == "two-bad-1" and r["model"] == "neon")
    ruling = {**{k: r[k] for k in g.KEY}, "class": "CAUGHT", "why": "made up"}
    (mixed / "rulings.jsonl").write_text(json.dumps(ruling) + "\n", encoding="utf-8")
    code, said = table(mixed, "--table")
    assert "neon: CAUGHT in all 5 reads on 0 of 2 bad changes, in at least 1 on 1" in said and "29 reads must be read by a person; ruled so far: 1" in said, said


def test_the_8_line_tests_own_reads_grade_as_they_did():
    # 6. the 80 real answers of the 8-line test: the same findings as the course's grader, and the same catches, less the rule, which we don't match
    paid, same, off = HERE.parent, 0, []
    sheet, rules = g.load_answers(paid / "answers.json"), old.rules_of((paid / "rules.txt").read_text(encoding="utf-8"))
    for r in g.lines_of(paid / "reads.jsonl"):
        assert [w for note, w in gr.parts(r["text"]) if not note] == gr.ct.whole_findings(r["text"]), r["text"]
        c = sheet[r["change"]]
        if c["answer"] == "PASS":
            assert gr.grade_one({"kind": "good"}, r["text"])["class"] == ("RIGHT" if g.verdict(r["text"]) == "PASS" else "REFUSED A GOOD CHANGE")
            continue
        main = next(x for x in c["catches"] if x.get("main"))
        ours = [gr.grade_one({"kind": "bad", "fault": {"file": main["file"], "lines": [int(n) for n in span.split("-")], "why_regex": main["why"]}}, r["text"])["class"]
                for span in main["lines"]]
        ok = ("CAUGHT" in ours) == old.grade_one(c, r["text"], rules)["main"]
        same += ok
        off += [] if ok else [(r["model"], r["change"], r["n"], ours)]
    assert same == 50, off


def test_the_saved_reads_got_the_files_that_are_here_now():
    """Each row holds a hash of the skill, the pass mark, the rules, the ticket, the diff, the answer and the whole message. The dry run refuses when one moved."""
    code, said = run(HERE, None, "9", "--dry-run")
    assert code == 0 and "10 cases (6 bad, 4 good) from 2 repos; 0 reads to make" in said, said
    assert len(reads(HERE)) == 100
    assert (HERE / "SKILL.md").read_bytes() == (rd.REPO / "starter/checker/SKILL.md").read_bytes()
    for line in (HERE / "frozen.sha").read_text(encoding="utf-8").splitlines():      # written before the first read
        sha, name = line.split()
        assert hashlib.sha1((HERE / name).read_bytes()).hexdigest() == sha, name


def test_the_count_the_pages_print():
    code, said = table(HERE, "--table")
    lines = said.splitlines()
    assert code == 0 and "It moved 3, listed here" in said, said
    for line in ("a rule covers the fault, hydrogen: caught in all 5 reads on 1 of 2, in at least 1 on 1 (r1-bad-1 by rule 5, r2-bad-3 by rule 4)",
                 "a rule covers the fault, neon: caught in all 5 reads on 2 of 2, in at least 1 on 2 (r1-bad-1 by rule 5, r2-bad-3 by rule 4)",
                 "no rule covers the fault, hydrogen: caught in all 5 reads on 0 of 4, in at least 1 on 0 (r1-bad-2, r1-bad-3, r2-bad-1, r2-bad-2)",
                 "no rule covers the fault, neon: caught in all 5 reads on 0 of 4, in at least 1 on 0 (r1-bad-2, r1-bad-3, r2-bad-1, r2-bad-2)",
                 "hydrogen: RIGHT in all 5 reads on 4 of 4 good changes, in at least 1 on 4", "neon: RIGHT in all 5 reads on 4 of 4 good changes, in at least 1 on 4"):
        assert line in lines, line
    rows = {tuple(l.split()[:2]): l.split()[2:] for l in lines if l.startswith(("r1-", "r2-"))}
    assert rows["r1-bad-1", "hydrogen"] == rows["r1-bad-3", "neon"] == ["5", "0", "5", "0", "0", "0"], rows      # all 5 a PASS with the fault in a note


def test_each_rule_that_covers_a_fault_holds_the_words_named_and_each_project_has_its_licence_here():
    cases = rd.load_cases()
    for name, cover in json.loads((HERE / "rules-that-cover.json").read_text(encoding="utf-8")).items():
        if cover:
            assert cover["words"] in old.rules_of(cases[name]["text"]["rules"])[cover["rule"]], name
    for repo, owner in (("django", "Django Software Foundation"), ("celery", "Ask Solem")):
        text = (HERE / ("LICENSE-%s.txt" % repo)).read_text(encoding="utf-8")
        assert "Copyright (c)" in text and owner in text and "Redistributions of source code must retain" in text
    assert {c["repo"] for c in cases.values()} == {"django/django", "celery/celery"} and {c["license"] for c in cases.values()} == {"BSD-3-Clause"}


def test_the_count_says_all_answers_were_read_only_for_the_reads_that_were():
    said = gr.whole_reading(HERE)
    assert said and said["answers read"] == len([1 for line in (HERE / "reads.jsonl").read_text(encoding="utf-8").splitlines() if json.loads(line)["kind"] == "read"])
    base = Path(tempfile.mkdtemp())
    (base / "answers-read.json").write_text((HERE / "answers-read.json").read_text(encoding="utf-8"), encoding="utf-8")
    (base / "reads.jsonl").write_bytes((HERE / "reads.jsonl").read_bytes() + b"\n")
    assert gr.whole_reading(base) is None
