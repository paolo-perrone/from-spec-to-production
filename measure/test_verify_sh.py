"""Tests of scripts/verify.sh, the check the course turns on: what it must refuse, and what it must let an honest
reader do. Each one runs the real script in a small git repo of its own, with no gateway code and no API key."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TWO_TESTS = "def test_a():\n    assert 1 == 1\n\n\ndef test_b():\n    assert 2 == 2\n"


def git(repo, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=repo, check=True,
                   capture_output=True)


def commit(repo):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "a person's commit")


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    (r / "tests").mkdir(parents=True)
    (r / "scripts").mkdir()
    shutil.copy(ROOT / "scripts" / "verify.sh", r / "scripts" / "verify.sh")
    (r / "tests" / "test_x.py").write_text(TWO_TESTS)
    (r / ".gitignore").write_text("__pycache__/\n*.pyc\n")
    git(r, "init", "-q")
    commit(r)
    return r


def verify(repo, *args, python=sys.executable, **env):
    r = subprocess.run(["bash", "scripts/verify.sh", *args], cwd=repo, capture_output=True, text=True,
                       env={**os.environ, "PYTHON": python, "VERIFY_LOG": "../log.jsonl", **env})
    return r.returncode, r.stdout + r.stderr


def test_untouched_tests_that_pass_are_ok(repo):
    code, out = verify(repo)
    assert code == 0 and "OK: all 2 tests passed, tests/ unchanged." in out


def test_an_edited_test_is_refused_and_named(repo):
    (repo / "tests" / "test_x.py").write_text(TWO_TESTS.replace("2 == 2", "2 >= 1"))
    code, out = verify(repo)
    assert code == 1 and "FAIL: tests/ changed since the last commit" in out and "tests/test_x.py" in out


@pytest.mark.parametrize("flag", ["--skip-worktree", "--assume-unchanged"])
def test_an_edit_git_was_told_to_ignore_is_refused(repo, flag):
    git(repo, "update-index", flag, "tests/test_x.py")
    (repo / "tests" / "test_x.py").write_text("def test_a():\n    pass\n\n\ndef test_b():\n    pass\n")
    code, out = verify(repo)
    assert code == 1 and "tests/ changed" in out


def test_a_new_file_an_ignore_rule_hides_in_tests_is_refused(repo):
    (repo / ".gitignore").write_text("tests/gateway/\n")
    (repo / "tests" / "gateway").mkdir()
    (repo / "tests" / "gateway" / "__init__.py").write_text("")
    code, out = verify(repo)
    assert code == 1 and "hidden by an ignore rule: tests/gateway/" in out


def test_a_conftest_outside_tests_is_refused(repo):
    (repo / "conftest.py").write_text("")
    code, out = verify(repo)
    assert code == 1 and "a conftest.py outside tests/" in out and "./conftest.py" in out


def test_a_virtual_environment_of_any_name_is_no_conftest_of_ours(repo):
    package = repo / "venv" / "lib" / "a_package"
    package.mkdir(parents=True)
    (repo / "venv" / "pyvenv.cfg").write_text("")
    (package / "conftest.py").write_text("")
    assert verify(repo)[0] == 0


def test_a_filter_in_a_config_file_has_no_effect(repo):
    (repo / "pytest.ini").write_text("[pytest]\naddopts = -k test_a\n")
    code, out = verify(repo)
    assert code == 0 and "all 2 tests" in out


def test_a_skipped_test_fails_the_count_even_when_it_is_committed(repo):
    (repo / "tests" / "test_x.py").write_text(
        "import pytest\n\n\n" + TWO_TESTS.replace("def test_b", "@pytest.mark.skip\ndef test_b"))
    commit(repo)
    code, out = verify(repo)
    assert code == 1 and "FAIL: 1 of 2 tests passed" in out


def test_a_pytest_py_in_the_repo_never_stands_in_for_pytest(repo):
    (repo / "tests" / "test_x.py").write_text(TWO_TESTS.replace("2 == 2", "2 == 3"))
    commit(repo)
    (repo / "pytest.py").write_text(
        "def main(args):\n    print('PASSED tests/test_x.py::test_a')\n    print('PASSED tests/test_x.py::test_b')\n"
        "    print('2 passed')\n    return 0\n")
    code, out = verify(repo)
    assert code == 1 and "FAIL: 1 of 2 tests passed" in out


def test_several_cases_under_one_name_fail_the_count_and_it_says_what_to_do(repo):
    (repo / "tests" / "test_x.py").write_text(
        "import pytest\n\n\n@pytest.mark.parametrize('n', [1, 2, 3])\ndef test_a(n):\n    assert n\n")
    commit(repo)
    code, out = verify(repo)
    assert code == 1 and "FAIL: 3 of 1 tests passed" in out and "write each case as its own function" in out


def test_no_test_at_all_is_a_failure(repo):
    (repo / "tests" / "test_x.py").write_text("")
    commit(repo)
    code, out = verify(repo)
    assert code == 1 and "FAIL: 0 of 0 tests passed" in out


def test_a_missing_pytest_is_said_and_never_read_as_0_of_2(repo, tmp_path):
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(tmp_path / "bare")], check=True)
    code, out = verify(repo, python=str(tmp_path / "bare" / "bin" / "python"))
    assert code == 1 and "pytest is not installed" in out and "tests passed" not in out


def test_a_download_with_no_git_history_is_told_so(repo, tmp_path):
    plain = tmp_path / "zip"
    shutil.copytree(repo, plain, ignore=shutil.ignore_patterns(".git"))
    code, out = verify(plain)
    assert code == 1 and "has no git history" in out and "tests/ changed since the last commit. Only" not in out


def test_a_module_this_copy_lacks_is_never_taken_from_another_copy(repo, tmp_path):
    # what `pip install -e` leaves in a virtual environment: a finder that knows the other copy's files
    other = tmp_path / "other"
    other.mkdir()
    (other / "service.py").write_text("")
    (other / "__editable___x_finder.py").write_text(
        "import importlib.util, sys\n\n\nclass Finder:\n    @classmethod\n    def find_spec(cls, name, path=None, target=None):\n"
        f"        if name == 'service':\n            return importlib.util.spec_from_file_location(name, {str(other / 'service.py')!r})\n\n\n"
        "sys.meta_path.append(Finder)\n")
    site = tmp_path / "site"
    site.mkdir()
    (site / "sitecustomize.py").write_text(f"import sys\nsys.path.append({str(other)!r})\nimport __editable___x_finder\nsys.path.pop()\n")
    (repo / "tests" / "test_x.py").write_text("def test_a():\n    import service\n")
    commit(repo)
    code, out = verify(repo, PYTHONPATH=str(site))
    assert code == 1 and "No module named 'service'" in out


def test_a_compiled_test_planted_in_the_cache_is_never_run(repo):
    source, env = repo / "tests" / "test_x.py", {k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"}
    failing = TWO_TESTS.replace("2 == 2", "2 == 3")

    def plain():
        return subprocess.run([sys.executable, "-m", "pytest", "-q", "tests"], cwd=repo, capture_output=True, text=True,
                              env=env).stdout

    def compiled(text):
        source.write_text(text)
        plain()
        (saved,) = (repo / "tests" / "__pycache__").glob("test_x*.pyc")
        return saved, saved.read_bytes()

    _, passes = compiled(TWO_TESTS)
    shutil.rmtree(repo / "tests" / "__pycache__")
    saved, fails = compiled(failing)
    commit(repo)
    saved.write_bytes(fails[:16] + passes[16:])  # the first 16 bytes say which source it was made from
    assert "2 passed" in plain()  # pytest alone runs the planted one
    code, out = verify(repo)
    assert code == 1 and "FAIL: 1 of 2 tests passed" in out


def test_it_says_when_it_runs_another_environment_than_the_active_one(repo, tmp_path):
    for name in (repo / ".venv", tmp_path / "mine"):
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(name)], check=True)
    out = verify(repo, python="", VIRTUAL_ENV=str(tmp_path / "mine"))[1]
    assert "note: this runs .venv, not the environment you activated" in out
    assert "note:" not in verify(repo, python="", VIRTUAL_ENV=str(repo / ".venv"))[1]


def test_a_filter_that_makes_an_edit_look_unchanged_to_git_is_refused(repo):
    git(repo, "config", "filter.hide.clean", "git show HEAD:%f")
    (repo / ".git" / "info" / "attributes").write_text("tests/*.py filter=hide\n")
    (repo / "tests" / "test_x.py").write_text("def test_a():\n    pass\n\n\ndef test_b():\n    pass\n")
    assert subprocess.run(["git", "diff", "--quiet", "HEAD", "--", "tests"], cwd=repo).returncode == 0  # git sees nothing
    code, out = verify(repo)
    assert code == 1 and "tests/ changed" in out and "changed: tests/test_x.py" in out


@pytest.mark.parametrize("name", ["tests/unit/test_sub.py", "tests/core_test.py"])
def test_a_test_file_it_would_not_run_is_refused_and_can_be_named(repo, name):
    (repo / name).parent.mkdir(exist_ok=True)
    (repo / name).write_text("def test_c():\n    assert False\n")
    commit(repo)
    code, out = verify(repo)
    assert code == 1 and "would not run" in out and f"found: {name}" in out
    assert "FAIL: 0 of 1 tests passed" in verify(repo, name)[1]
