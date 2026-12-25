"""Tests of starter/, the files a reader copies into their own repo: on a pytest project and on one whose tests are a
plain shell script."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

STARTER = Path(__file__).resolve().parent.parent / "starter"
SERVICE = """answers = {}


def ask(prompt, model):
    if prompt in answers:
        return {"text": answers[prompt], "cached": True, "cost_usd": 0}
    reply = model(prompt)
    if not reply["cut_off"]:
        answers[prompt] = reply["text"]
    return {"text": reply["text"], "cached": False, "cost_usd": 0.01}
"""


def git(repo, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=repo, check=True,
                   capture_output=True)


def commit(repo):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "a person's commit")


def verify(repo):
    env = {**os.environ, "PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}"}
    r = subprocess.run(["bash", "scripts/verify.sh"], cwd=repo, capture_output=True, text=True, env=env)
    return r.returncode, r.stdout + r.stderr


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "their-repo"
    shutil.copytree(STARTER, r)
    git(r, "init", "-q")
    commit(r)
    return r


def test_it_fails_before_the_code_exists_and_passes_once_it_does(repo):
    code, out = verify(repo)
    assert code == 1 and "FAIL: the tests did not pass." in out and "No module named 'service'" in out
    (repo / "service.py").write_text(SERVICE)
    code, out = verify(repo)
    assert code == 0 and "OK: the tests passed, and no locked file changed since commit" in out
    assert verify(repo)[0] == 0  # the caches pytest leaves behind never count as a change


def test_an_edited_test_stops_it_before_any_test_runs(repo):
    test = repo / "tests" / "test_first_rule.py"
    test.write_text(test.read_text().replace("calls == 1", "calls >= 1"))
    code, out = verify(repo)
    assert code == 1 and " changed: tests/test_first_rule.py" in out and "$ python3" not in out


def test_a_test_hidden_from_git_or_deleted_or_a_new_setting_stops_it(repo):
    git(repo, "update-index", "--skip-worktree", "tests/test_first_rule.py")
    (repo / "tests" / "test_first_rule.py").write_text("")
    assert " changed: tests/test_first_rule.py" in verify(repo)[1]
    (repo / "tests" / "test_first_rule.py").unlink()
    assert " deleted: tests/test_first_rule.py" in verify(repo)[1]
    git(repo, "update-index", "--no-skip-worktree", "tests/test_first_rule.py")
    git(repo, "checkout", "-q", "--", "tests")
    (repo / "pytest.ini").write_text("[pytest]\naddopts = -k nothing\n")
    assert " new: pytest.ini" in verify(repo)[1]
    (repo / ".gitignore").write_text("pytest.ini\n")
    code, out = verify(repo)
    assert code == 1 and " new, hidden by an ignore rule: pytest.ini" in out


def test_it_runs_any_test_command_on_any_tests_folder(repo):
    shutil.rmtree(repo / "tests")
    (repo / "spec").mkdir()
    (repo / "spec" / "run.sh").write_text("test -f built\n")
    script = repo / "scripts" / "verify.sh"
    text = script.read_text().replace('"python3 -m pytest tests -q"', '"sh spec/run.sh"').replace('LOCKED="tests ', 'LOCKED="spec ')
    script.write_text(text)
    commit(repo)
    assert verify(repo)[0] == 1
    (repo / "built").write_text("")
    assert verify(repo)[0] == 0
    (repo / "spec" / "run.sh").write_text("true\n")
    code, out = verify(repo)
    assert code == 1 and " changed: spec/run.sh" in out


def test_it_says_what_is_missing_before_the_first_commit(tmp_path):
    shutil.copytree(STARTER, tmp_path / "new")
    git(tmp_path / "new", "init", "-q")
    assert "no commit yet" in verify(tmp_path / "new")[1]
    git(tmp_path / "new", "add", "SPEC.md")
    git(tmp_path / "new", "commit", "-q", "-m", "the spec alone")
    assert "tests is in no commit" in verify(tmp_path / "new")[1]


def test_every_locked_path_has_an_owner_on_github(repo):
    line = next(x for x in (repo / "scripts" / "verify.sh").read_text().splitlines() if x.startswith("LOCKED="))
    locked = line.split('"')[1].split()
    owned = [x.split()[0].strip("/") for x in (repo / ".github" / "CODEOWNERS").read_text().splitlines() if x.startswith("/")]
    assert set(locked) <= set(owned)


def test_a_skipped_test_fails_the_run_even_when_it_is_committed(repo):
    (repo / "service.py").write_text(SERVICE)
    test = repo / "tests" / "test_first_rule.py"
    test.write_text(test.read_text().replace("def test_a_failed_request", "@pytest.mark.skip\ndef test_a_failed_request"))
    commit(repo)
    code, out = verify(repo)
    assert code == 1 and "FAIL: a test was skipped or left out" in out


def test_a_setup_file_above_the_repo_is_refused(repo, tmp_path):
    (tmp_path / "pytest.ini").write_text("[pytest]\naddopts = --co\n")
    code, out = verify(repo)
    assert code == 1 and "above this repo, can change what your tests report" in out
