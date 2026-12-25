"""Tests of starter/scripts/replay_breaks.py, on small git repos with pytest and with a shell script as the tests."""
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "starter" / "scripts" / "replay_breaks.py"
CODE = "LIMIT = 4096\n\n\ndef allowed(n):\n    return 1 <= n <= LIMIT\n"
TESTS = "from service import allowed\n\n\ndef test_over():\n    assert not allowed(4097)\n"
BREAKS = [
    {"rule": "over the limit is refused", "file": "service.py", "find": "LIMIT = 4096", "replace": "LIMIT = 9999"},
    {"rule": "the limit itself is allowed", "file": "service.py", "find": "LIMIT = 4096", "replace": "LIMIT = 4095"},
]


def git(repo, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=repo, check=True,
                   capture_output=True)


def commit(repo):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "a person's commit")


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "their-repo"
    r.mkdir()
    (r / "service.py").write_text(CODE)
    (r / "test_service.py").write_text(TESTS)
    (r / ".gitignore").write_text("__pycache__/\n.pytest_cache/\n")
    (r / "breaks.json").write_text(json.dumps(BREAKS))
    git(r, "init", "-q")
    commit(r)
    return r


PYTEST = ("--", sys.executable, "-m", "pytest", "-q")


def replay(repo, *args):
    r = subprocess.run([sys.executable, str(SCRIPT), *(args or PYTEST)], cwd=repo, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def test_it_tells_a_caught_break_from_a_missed_one_and_puts_the_file_back(repo):
    code, out = replay(repo)
    assert code == 1
    assert "1  caught: over the limit is refused" in out and "2  missed: the limit itself is allowed" in out
    assert "your tests caught 1 of 2 breaks" in out and "break 2: the limit itself is allowed" in out
    assert (repo / "service.py").read_text() == CODE
    assert subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True).stdout == ""


def test_the_missing_test_turns_it_green(repo):
    (repo / "test_service.py").write_text(TESTS + "\n\ndef test_at():\n    assert allowed(4096)\n")
    subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=repo, check=True, capture_output=True)  # fills the cache
    code, out = replay(repo)  # 4096 to 4095 keeps the file's size, so a cached build would hide the break
    assert code == 0 and "your tests caught 2 of 2 breaks" in out


def test_an_accepted_gap_passes_and_a_dropped_test_goes_red(repo):
    assert replay(repo, "--accept", *PYTEST)[0] == 0
    assert [b.get("known_gap") for b in json.loads((repo / "breaks.json").read_text())] == [None, True]
    code, out = replay(repo)
    assert code == 0 and "2  missed (a known gap)" in out
    (repo / "test_service.py").write_text("from service import allowed\n\n\ndef test_one():\n    assert allowed(1)\n")
    code, out = replay(repo)
    assert code == 1 and "break 1: over the limit is refused" in out and "break 2" not in out


def test_a_known_gap_a_test_now_catches_is_named(repo):
    replay(repo, "--accept", *PYTEST)
    (repo / "test_service.py").write_text(TESTS + "\n\ndef test_at():\n    assert allowed(4096)\n")
    code, out = replay(repo)
    assert code == 0 and "take \"known_gap\" out of them: 2" in out


def test_a_break_whose_text_is_gone_is_out_of_date_and_the_others_are_judged(repo):
    (repo / "breaks.json").write_text(json.dumps([BREAKS[0], {**BREAKS[1], "find": "LIMIT = 5000"}]))
    code, out = replay(repo)
    assert code == 2 and "caught 1 of 1 breaks" in out and "out of date" in out and ": 2. Update" in out


def test_it_judges_nothing_when_the_tests_fail_before_any_break(repo):
    (repo / "test_service.py").write_text("def test_no():\n    assert False\n")
    code, out = replay(repo)
    assert code == 2 and "your tests fail before any break" in out and "caught" not in out


def test_it_changes_no_file_that_holds_uncommitted_edits(repo):
    (repo / "service.py").write_text(CODE + "# mine\n")
    code, out = replay(repo)
    assert code == 2 and "Commit them first" in out and (repo / "service.py").read_text() == CODE + "# mine\n"


@pytest.mark.parametrize("text, says", [
    (None, "there is no breaks.json"), ("[", "not valid JSON"), ("[]", "at least one break"),
    ('[{"rule": "r"}]', "break 1 in breaks.json needs"),
    ('[{"rule": "r", "file": "../x", "find": "a", "replace": "b"}]', "no file in this folder"),
    ('[{"rule": "r", "file": "service.py", "find": "a", "replace": "a"}]', "changes nothing")])
def test_a_list_it_cannot_use_is_said_in_a_sentence(repo, text, says):
    (repo / "breaks.json").unlink() if text is None else (repo / "breaks.json").write_text(text)
    code, out = replay(repo)
    assert code == 2 and says in out and "Traceback" not in out


def test_no_command_is_said_in_a_sentence(repo):
    assert "name your test command after --" in replay(repo, "--accept")[1]


def test_any_test_command_works_and_a_run_that_hangs_is_stopped(repo, monkeypatch):
    (repo / "run.sh").write_text("grep -q 'LIMIT = 4096' service.py\n")
    code, out = replay(repo, "--", "sh", "run.sh")
    assert code == 0 and "caught 2 of 2" in out
    sys.path.insert(0, str(SCRIPT.parent))
    import replay_breaks
    start = time.monotonic()
    caught, _, _ = replay_breaks.run_tests(["sh", "-c", "sleep 20 & sleep 20"], limit=0.5)
    assert caught and time.monotonic() - start < 5


def test_a_break_that_only_stops_the_code_from_loading_is_not_judged(repo):
    (repo / "breaks.json").write_text(json.dumps([BREAKS[0], {**BREAKS[1], "replace": "LIMIT = = 4095"}]))
    code, out = replay(repo)
    assert code == 2 and "2  does not load" in out and "caught 1 of 1 breaks" in out and "no valid Python: 2" in out


def test_tests_that_run_another_copy_of_the_code_are_refused(repo, tmp_path):
    # what a virtual environment copied with the repo does: the tests load the first folder's code
    first = tmp_path / "first"
    first.mkdir()
    (first / "service.py").write_text(CODE)
    (repo / "test_service.py").write_text(f"import sys\nsys.path.insert(0, {str(first)!r})\n" + TESTS)
    code, out = replay(repo)
    assert code == 2 and "they don't run this copy of it" in out and "missed" not in out
    assert (repo / "service.py").read_text() == CODE


def test_the_starters_example_runs_where_it_is_and_prints_what_its_readme_says(tmp_path):
    r = tmp_path / "course"
    shutil.copytree(ROOT / "starter", r / "starter", ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    git(tmp_path, "init", "-q", "course")
    (r / ".gitignore").write_text("__pycache__/\n.pytest_cache/\n")
    commit(r)
    out = subprocess.run([sys.executable, "../scripts/replay_breaks.py", "--", sys.executable, "-m", "pytest", "../tests", "-q"],
                         cwd=r / "starter" / "example", capture_output=True, text=True)
    assert out.returncode == 1, out.stdout + out.stderr
    said = [line for line in out.stdout.splitlines() if not line.startswith("your tests pass with no break")]
    readme = [line.strip() for line in (ROOT / "starter" / "README.md").read_text().splitlines()]
    assert len(said) == 5 and all(line.strip() in readme for line in said)


def test_a_build_that_goes_by_file_dates_is_made_again_for_each_break(repo):
    # make copies the "source" only when it is newer than what it built last, as a compiler would
    (repo / "Makefile").write_text("built: service.py\n\tcp service.py built\ntest: built\n\tgrep -q 'LIMIT = 4096' built\n")
    (repo / ".gitignore").write_text("built\n__pycache__/\n.pytest_cache/\n")
    missed = {"rule": "nothing checks the blank lines", "file": "service.py", "find": "\n\n\ndef", "replace": "\n\ndef"}
    for breaks, says in ([[missed, *BREAKS], "caught 2 of 3"], [[*BREAKS, missed], "caught 2 of 3"]):
        (repo / "breaks.json").write_text(json.dumps(breaks))
        code, out = replay(repo, "--", "make", "test")
        assert code == 1 and says in out, out
    assert subprocess.run(["make", "test"], cwd=repo).returncode == 0  # and the reader's own build is good afterwards


def test_a_break_can_hold_several_edits_and_the_courses_own_list_is_read(repo):
    two = {"rule": "both", "file": "service.py", "change": [{"find": "LIMIT = 4096", "replace": "TOP = 9"}, {"find": "<= LIMIT", "replace": "<= TOP"}]}
    (repo / "breaks.json").write_text(json.dumps([two]))
    (repo / "test_service.py").write_text(TESTS + "\n\ndef test_ten():\n    assert allowed(10)\n")
    code, out = replay(repo)
    assert code == 0 and "caught 1 of 1 breaks" in out
    sys.path.insert(0, str(SCRIPT.parent))
    import replay_breaks
    course = json.loads((ROOT / "measure" / "breaks_part2.json").read_text())
    assert all(replay_breaks.edits_of(b) for b in course) and len(course) == 47
