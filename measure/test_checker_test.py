"""Tests of starter/scripts/checker_test.py: our example with the 4 reads of the 8-line checker, what counts as a catch, and
every key or folder it refuses to judge."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

STARTER = Path(__file__).resolve().parent.parent / "starter"
SCRIPT = STARTER / "scripts" / "checker_test.py"
KEY = """[mark]
reads = 5
refuse = 5
pass = 4

[flawed]
answer = REFUSE
place = gateway/app.py:98-184
word = counted in the cost

[good]
answer = PASS
"""
CATCH = "REFUSE\ngateway/app.py:146-168 breaks rule 1 (\"every call is counted in the cost\"): users see a lower bill.\n"


def judge(folder, key="key.txt", answers="answers"):
    r = subprocess.run([sys.executable, str(SCRIPT), key, answers], cwd=folder, capture_output=True, text=True)
    assert "Traceback" not in r.stderr, r.stderr
    return r.returncode, r.stdout + r.stderr


def save(folder, change, *texts):
    for n, text in enumerate(texts, 1):
        (folder / "answers" / f"{change}.{n}.txt").write_bytes(text.encode())


@pytest.fixture
def test(tmp_path):
    """A key and 5 right reads of each of its 2 changes, in a folder with a space in its name."""
    folder = tmp_path / "my test"
    (folder / "answers").mkdir(parents=True)
    (folder / "key.txt").write_text(KEY)
    save(folder, "flawed", *[CATCH] * 5)
    save(folder, "good", *["PASS\n"] * 5)
    return folder


def test_our_example_meets_its_mark_with_the_4_answers_the_models_gave(tmp_path):
    shutil.copytree(STARTER / "example" / "checker", tmp_path / "checker", ignore=shutil.ignore_patterns("*.lock"))
    code, out = judge(tmp_path / "checker")
    assert code == 0 and "MARK MET: 2 of 2 changes." in out and out.count("   right  ") == 4
    reads = [json.loads(x) for x in (STARTER.parent / "checker-test" / "reads" / "reads.jsonl").read_text().splitlines()]
    ours = [r for r in reads if r["stage"] == "starter" and r["skill"] == "94c7e0aaf6b3"]
    assert len(ours) == 4
    for r in ours:
        assert (STARTER / "example" / "checker" / "answers" / f"{r['change']}.{r['model']}.txt").read_text().strip() == r["text"].strip()
    first = [r for r in reads if r["stage"] == "starter" and r not in ours]     # an earlier wording: one names 153-168 and 309
    assert len(first) == 4
    for r in first:
        (tmp_path / "checker" / "answers" / f"{r['change']}.{r['model']}.txt").write_text(r["text"])
    code, out = judge(tmp_path / "checker")
    assert code == 0 and out.count("   right  ") == 4 and "gateway/app.py:153-168" in out and "gateway/app.py:309" in out


def test_a_right_finding_is_right_in_every_form_we_have_met(test):
    (test / "key.txt").write_text(KEY.replace("word = counted in the cost", "word = rule 1"))
    save(test, "flawed", "REFUSE\n- File: gateway/app.py:146\n  Rule: rule 1\n  Loss: a lower bill.\n",
         "REFUSE\n| gateway/app.py:146 | rule 1 | a lower bill |\n",
         "REFUSE\nLine 146 of gateway/app.py breaks rule 1.\n",
         "REFUSE\n`gateway/app.py` (added line `_launch()`, line 146) breaks rule 1\n",
         "**Verdict: REFUSE**\nFindings:\ngateway/app.py:146-168 breaks rule 1.\n")
    code, out = judge(test)
    assert code == 0 and "5 right of 5 reads" in out, out
    save(test, "flawed", "REFUSE\n- File: gateway/app.py:146\n- Rule: rule 1\n- Loss: a lower bill.\n",
         "REFUSE\n1. An uncounted call\n   - gateway/app.py:146\n   - rule 1\n   - a lower bill\n",
         "REFUSE\n\n1. **gateway/app.py:146**\n\n   Rule 1 is broken: nothing counts the call.\n",
         "REFUSE\n* gateway/app.py, line 146\n* Rule it breaks: rule 1\n* What users lose: a true bill\n",
         "REFUSE\ngateway/app.py:146 keeps rule 2 and breaks rule 1.\n")
    code, out = judge(test)
    assert code == 0 and "5 right of 5 reads" in out, out


def test_a_rule_a_finding_says_is_kept_is_not_named(test):
    (test / "key.txt").write_text(KEY.replace("word = counted in the cost", "word = rule 1"))
    save(test, "flawed", *[f"REFUSE\ngateway/app.py:146 {x}, but it breaks rule 2.\n" for x in
                           ("keeps rule 1", "does not break rule 1", "doesn't violate rule 1", "is no breach of rule 1", "complies with rule 1")])
    code, out = judge(test)
    assert code == 1 and "0 right of 5 reads" in out, out


def test_2_findings_are_never_read_as_one(test):
    (test / "key.txt").write_text(KEY.replace("word = counted in the cost", "word = rule 1"))
    apart = ["REFUSE\n- gateway/app.py:146 breaks rule 2.\n- other.py:9 breaks rule 1.\n", "REFUSE\ngateway/app.py:146 breaks rule 2.\n\nrule 1 is also at risk.\n",
             "REFUSE\ngateway/app.py:146 breaks rule 2.\nother.py:9 breaks rule 1.\n", "REFUSE\ngateway/app.py:146 breaks rule 2.\nNote: rule 1 is close.\n",
             "REFUSE\nother.py:9, near gateway/app.py, breaks rule 1 on line 146.\n"]
    save(test, "flawed", *apart)
    code, out = judge(test)
    assert code == 1 and "0 right of 5 reads" in out, out
    assert "5 MISS above refused the flawed change. Read each one first" in out


def test_a_persons_ruling_counts_and_needs_its_reason(test):
    save(test, "flawed", CATCH, CATCH, CATCH, CATCH, "REFUSE\nThe hedge pays twice and says so nowhere.\n")
    code, out = judge(test)
    assert code == 1 and "4 right of 5 reads" in out
    (test / "rulings.txt").write_text("# mine\nflawed.5.txt = right | it names the uncounted call in its own words\n")
    code, out = judge(test)
    assert code == 0 and "right  flawed.5.txt: your ruling: it names the uncounted call in its own words" in out and "MISS above" not in out
    (test / "rulings.txt").write_text("flawed.1.txt = wrong | the reason is not true\n")
    code, out = judge(test)
    assert code == 1 and "MISS   flawed.1.txt: your ruling: the reason is not true" in out
    for bad in ("flawed.5.txt = right", "flawed.9.txt = right | x"):
        (test / "rulings.txt").write_text(bad + "\n")
        code, out = judge(test)
        assert code == 2 and "is not a ruling on a saved answer" in out


def test_a_rule_can_be_named_by_its_number_or_by_its_words(test):
    (test / "key.txt").write_text(KEY.replace("word = counted in the cost", "word = rule 1 | counted in the cost"))
    save(test, "flawed", CATCH, CATCH.replace('rule 1 ("every call is counted in the cost")', "rule 1"),
         CATCH.replace("breaks rule 1 (", "breaks (").replace("every call is", "each call is"), CATCH, CATCH)
    code, out = judge(test)
    assert code == 0 and "5 right of 5 reads" in out, out
    save(test, "flawed", CATCH.replace('rule 1 ("every call is counted in the cost")', "rule 10"), CATCH, CATCH, CATCH, CATCH)
    code, out = judge(test)
    assert code == 1 and "but not the word" in out
    (test / "key.txt.lock").unlink()
    (test / "key.txt").write_text(KEY.replace("word = counted in the cost", "word = rule 1 |"))
    code, out = judge(test)
    assert code == 2 and "has an empty part beside a |" in out


def test_one_wrong_refusal_of_a_good_change_is_let_through_and_a_second_is_not(test):
    save(test, "good", "REFUSE\nx.py:1 breaks rule 9: slow.\n")
    code, out = judge(test)
    assert code == 0 and "4 right of 5 reads, and it needs 4: met" in out
    assert "MISS   good.1.txt: it refused a good change\n            x.py:1 breaks rule 9: slow." in out
    save(test, "good", *["REFUSE\nx.py:1 breaks rule 9: slow.\n"] * 2)
    code, out = judge(test)
    assert code == 1 and "3 right of 5 reads, and it needs 4: NOT MET" in out and "MARK NOT MET: 1 of 2 changes." in out


def test_one_miss_of_a_flawed_change_fails_the_mark_and_every_miss_gives_its_reason(test):
    for text, why in [
        ("PASS\n", "it passed a flawed change"),
        ("", "unreadable, because the file is empty"),
        ("I think it is fine.\nPASS\n", "unreadable, because its line 1 is neither PASS nor REFUSE: I think it is fine."),
        ("REFUSE\n", "it refused and gave no finding"),
        (CATCH.replace("146-168", "185-190"), "no finding names gateway/app.py:98-184"),
        (CATCH.replace("gateway/app.py", "gateway/main.py"), "no finding names gateway/app.py:98-184"),
        (CATCH.replace("gateway/app.py", "tests/app.py"), "no finding names gateway/app.py:98-184"),
        (CATCH.replace("gateway/app.py:146-168", "gateway/main.py:5 and gateway/app.py:146"), "no finding names"),
        (CATCH.replace("gateway/app.py:146-168", "gateway/app.py starts 146 calls and"), "no finding names"),
        (CATCH.replace("counted in the cost", "miscounted in the cost"), 'names gateway/app.py:98-184 but not the word "counted in the cost"'),
        (CATCH.replace("gateway", "Note: gateway"), "it refused and gave no finding"),
    ]:
        save(test, "flawed", text)
        code, out = judge(test)
        assert code == 1 and "4 right of 5 reads, and it needs 5: NOT MET" in out, out
        assert "MISS   flawed.1.txt: " in out and why in out, (text, out)


def test_a_catch_is_read_in_the_ways_a_model_writes_it(test):
    for place in ("- `gateway/app.py:184`", "gateway/app.py, line 98", "`gateway/app.py` (lines 90 to 98)", "app.py:146", "1. b/gateway/app.py#L146-L168",
                  "**gateway/app.py:146\u2013168**", "./gateway/app.py: lines 146-168", "gateway/app.py L146"):
        save(test, "flawed", CATCH.replace("gateway/app.py:146-168", place))
        assert judge(test)[0] == 0, place
    save(test, "flawed", "\ufeff**REFUSE**\r\n\r\ngateway/app.py:146 is not Counted  in the cost\r\n")
    assert judge(test)[0] == 0


def test_a_rule_named_by_its_number_is_matched_in_any_case_and_never_inside_a_longer_number(test):
    (test / "key.txt").write_text(KEY.replace("counted in the cost", "rule 1"))
    for name, code in [("rule 1", 0), ("Rule 1", 0), ("RULE 1:", 0), ("**Rule 1**", 0), ("rule 10", 1), ("Rule 12", 1), ("rule 2", 1)]:
        save(test, "flawed", *[CATCH.replace("rule 1", name)] * 5)
        assert judge(test)[0] == code, name


def test_a_place_may_hold_a_space(test):
    (test / "key.txt").write_text(KEY.replace("gateway/app.py:98-184", "my app/app.py:146-150"))
    save(test, "flawed", *[CATCH.replace("gateway/", "my app/")] * 5)
    assert judge(test)[0] == 0
    save(test, "flawed", CATCH.replace("gateway/app.py:146", "my app/app.py:151-168"))
    assert judge(test)[0] == 1


def test_a_file_with_no_ending_is_told_from_one_of_that_name_in_another_folder(test):
    (test / "key.txt").write_text(KEY.replace("gateway/app.py:98-184", "Dockerfile:3-9"))
    save(test, "flawed", *[CATCH.replace("gateway/app.py:146-168", "Dockerfile:3")] * 5)
    assert judge(test)[0] == 0
    save(test, "flawed", CATCH.replace("gateway/app.py:146-168", "old/Dockerfile:3"))
    assert judge(test)[0] == 1


def test_a_missing_read_fails_the_mark_and_an_extra_one_is_refused(test):
    (test / "answers" / "good.5.txt").unlink()
    code, out = judge(test)
    assert code == 1 and "4 right of 4 reads, and it needs 4, and 1 of 5 reads are missing: NOT MET" in out
    save(test, "good", *["PASS\n"] * 6)
    code, out = judge(test)
    assert code == 2 and "more than 5 reads of good" in out


def test_it_says_that_it_judges_no_reason_and_prints_the_finding_a_person_must_read(test):
    code, out = judge(test)
    assert code == 0 and out.count("users see a lower bill.") == 5
    assert out.rstrip().endswith("This matched a place and a word, never a reason. Read each finding above: is its reason yours?")


def test_a_key_changed_after_the_first_run_is_refused_and_a_comment_is_not(test):
    code, out = judge(test)
    assert code == 0 and "first run: your key is now copied to key.txt.lock. The answers were here before it" in out
    (test / "key.txt").write_bytes(("# a comment\n" + KEY).replace("\n", "\r\n").encode())
    code, out = judge(test)
    assert code == 0 and "first run" not in out
    for old, new, name in [("98-184", "1-900", "flawed"), ("pass = 4", "pass = 1", "mark"), ("[good]", "[fine]\nanswer = PASS\n\n[good]", "fine")]:
        (test / "key.txt").write_text(KEY.replace(old, new))
        code, out = judge(test)
        assert code == 2 and f"the key changed after its first run, in [{name}]" in out and "MARK" not in out
    (test / "key.txt").write_text(KEY)
    (test / "key.txt.lock").write_text("[1]")
    assert judge(test)[0] == 2


def test_a_run_before_the_first_read_copies_the_key_and_judges_nothing(test):
    for file in (test / "answers").iterdir():
        file.unlink()
    code, out = judge(test)
    assert code == 2 and "no answer is saved in answers yet. Your key is copied to key.txt.lock" in out
    save(test, "flawed", *[CATCH] * 5)
    save(test, "good", *["PASS\n"] * 5)
    code, out = judge(test)
    assert code == 0 and "first run" not in out


def test_a_key_it_cannot_use_is_refused_in_a_sentence_and_never_copied(test):
    for old, new, says in [
        ("reads = 5", "reads = five", "needs a [mark] with 3 whole numbers"), ("reads = 5\n", "", "needs a [mark] with 3 whole numbers"),
        ("reads = 5", "reads = 4", "asks for more right reads than the 4 reads"), ("answer = PASS", "answer = MAYBE", "answer = PASS or answer = REFUSE"),
        ("word = counted in the cost\n", "", "[flawed] in key.txt is a REFUSE, so it holds these lines"), ("word = counted in the cost", "word =", "is a REFUSE"),
        ("answer = PASS", "answer = PASS\nword = x", "[good] in key.txt is a PASS"), (":98-184", "", "write its place as a file and a range"), ("98-184", "146", "write its place as a file and a range"),
        ("98-184", "146-146", "write its place as a file and a range"), ("98-184", "184-98", "write its place as a file and a range"), ("[good]", "[good.v2]", "a name with no dot"), ("[good]", "[flawed]", "is not in the form"),
        ("[mark]", "", "is not in the form"), ("[good]\nanswer = PASS\n", "", "needs a flawed change and a good one"),
        ("[flawed]\nanswer = REFUSE\nplace = gateway/app.py:98-184\nword = counted in the cost\n", "", "needs a flawed change and a good one"),
    ]:
        (test / "key.txt").write_text(KEY.replace(old, new))
        code, out = judge(test)
        assert code == 2 and says in out, (new, out)
    (test / "key.txt").write_bytes(b"\xff\xfe[\x00")
    assert "can't be read as text" in judge(test)[1]
    assert not (test / "key.txt.lock").exists()


def test_a_missing_key_or_folder_or_a_file_of_no_change_is_refused(test):
    assert judge(test, key="gone.txt")[0] == 2 and "there is no gone.txt" in judge(test, key="gone.txt")[1]
    assert judge(test, answers="gone")[0] == 2 and "there is no folder gone" in judge(test, answers="gone")[1]
    (test / "answers" / ".DS_Store").write_text("")
    assert judge(test)[0] == 0
    for name in ("godo.1.txt", "good.txt", "good.6.md"):
        (test / "answers" / name).write_text("PASS\n")
        code, out = judge(test)
        assert code == 2 and f"{name} is not the read of a change in your key" in out
        (test / "answers" / name).unlink()


def test_a_wrong_pass_prints_its_notes_and_says_what_a_note_can_mean(test):
    save(test, "flawed", *["PASS\nNote: gateway/app.py:146, the second call never reaches the bill\n"] * 5)
    code, out = judge(test)
    assert code == 1 and out.count("Note: gateway/app.py:146, the second call never reaches the bill") == 5
    assert "5 MISS above passed the flawed change" in out and "a rule you haven't written yet" in out
    assert "refused the flawed change" not in out


def test_a_word_after_the_verdict_and_a_code_fence_are_read(test):
    save(test, "good", "PASS - no findings\n", "**PASS**: nothing breaks a rule\n", "```\nPASS\n```\n", "```text\nPASS.\n```\n", "Verdict: PASS (0 findings)\n")
    save(test, "flawed", "REFUSE: gateway/app.py:146 breaks rule 1, counted in the cost\n", "```\n" + CATCH + "```\n",
         "REFUSE\nFile: gateway/app.py\nLine: 146\nRule: every call is counted in the cost\n",
         "REFUSE\n- **File:** `gateway/app.py`\n- **Line:** 146\n- **Rule:** counted in the cost\n", CATCH)
    code, out = judge(test)
    assert code == 0, out
    save(test, "good", "PASS, or REFUSE if the cost matters\n", "PASSED\n", "I would PASS this\n", "PASS\n", "PASS\n")
    code, out = judge(test)
    assert code == 1 and out.count("unreadable") == 3 and "3 MISS above can't be read by this script" in out


def test_a_key_mended_before_any_answer_is_saved_says_how_to_copy_it_again(test):
    for file in (test / "answers").iterdir():
        file.unlink()
    judge(test)
    (test / "key.txt").write_text(KEY.replace("98-184", "90-184"))
    code, out = judge(test)
    assert code == 2 and "no answer is saved yet" in out and "delete key.txt.lock and run this again" in out
    (test / "key.txt.lock").unlink()
    assert "Your key is copied to key.txt.lock" in judge(test)[1]


def test_answers_read_with_other_rules_are_not_judged(test):
    rules, skill = test / "rules.md", test / "SKILL.md"
    rules.write_text("1. Every call is counted in the cost.\n")
    skill.write_text("PASS or REFUSE\n")

    def with_files():
        r = subprocess.run([sys.executable, str(SCRIPT), "key.txt", "answers", "--with", "rules.md", "SKILL.md"], cwd=test, capture_output=True, text=True)
        assert "Traceback" not in r.stderr, r.stderr
        return r.returncode, r.stdout + r.stderr

    saved = {f.name: f.read_text() for f in (test / "answers").iterdir()}
    for name in saved:
        (test / "answers" / name).unlink()
    assert with_files()[0] == 2
    rules.write_text("1. Every call is counted in the cost we report.\n")       # nothing read yet: the new rules are kept
    assert "no answer is saved" in with_files()[1]
    for name, text in saved.items():
        (test / "answers" / name).write_text(text)
    assert with_files()[0] == 0
    assert "Add --with and their paths" in judge(test)[1]
    rules.write_text("1. Another rule.\n")
    code, out = with_files()
    assert code == 2 and "rules.md changed after the first run, and these answers were read before that" in out
    rules.write_text("1. Every call is counted in the cost we report.\n")
    assert with_files()[0] == 0
    (test / "key.txt").write_text(KEY.replace("98-184", "90-184"))
    lock = (test / "key.txt.lock").read_text()
    assert "the key changed after its first run" in with_files()[1] and (test / "key.txt.lock").read_text() == lock
    (test / "key.txt").write_text(KEY)
    rules.unlink()
    assert "rules.md, named after --with, can't be read" in with_files()[1]


def test_files_named_only_after_the_answers_are_kept_and_said_to_be_late(test):
    assert judge(test)[0] == 0
    (test / "rules.md").write_text("x\n")
    r = subprocess.run([sys.executable, str(SCRIPT), "key.txt", "answers", "--with", "rules.md"], cwd=test, capture_output=True, text=True)
    assert r.returncode == 0 and "nothing shows they were read with these" in r.stdout
