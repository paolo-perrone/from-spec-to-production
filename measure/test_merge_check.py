"""Tests of starter/scripts/merge_check.py, on a small git repo with the shape of Part 3: a routing file, a cache file,
and one cache test that passes only once the routing agent's work is merged."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "starter" / "scripts" / "merge_check.py"
ROUTING = "def choose(quality):\n    return 'fast'\n"
CACHE = "def key(prompt, quality):\n    return None\n"
TEST_ROUTING = "from routing import choose\n\n\ndef test_fast():\n    assert choose('fast') == 'fast'\n"
TEST_CACHE = ("from cache import key\n\n\ndef test_prompt():\n    assert key('a', 'fast') != key('b', 'fast')\n\n\n"
              "def test_other_model():\n    assert key('a', 'fast') != key('a', 'best')\n")
SPLIT = {"base": "main", "tests": ["tests/"], "agents": [
    {"name": "routing", "branch": "w1", "owns": ["routing.py", "tests/test_routing.py"],
     "check": f"{sys.executable} -m pytest tests/test_routing.py -q"},
    {"name": "cache", "branch": "w2", "owns": ["cache.py", "tests/test_cache.py"],
     "check": f"{sys.executable} -m pytest tests/test_cache.py -q"}]}
ALL = ("--", sys.executable, "-m", "pytest", "-q", "tests")


def git(repo, *args):
    r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=repo, check=True,
                       capture_output=True, text=True)
    return r.stdout.strip()


def commit(repo, branch, files):
    git(repo, "switch", "-q", branch)
    for name, text in files.items():
        path = repo / name
        path.unlink() if text is None else path.write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "a person's commit")
    git(repo, "switch", "-q", "main")


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "their-repo"
    (r / "tests").mkdir(parents=True)
    git(r, "init", "-q", "-b", "main")
    for name, text in {"routing.py": ROUTING, "cache.py": CACHE, "tests/test_routing.py": TEST_ROUTING,
                       "tests/test_cache.py": TEST_CACHE, ".gitignore": "__pycache__/\n.pytest_cache/\n",
                       "split.json": json.dumps(SPLIT)}.items():
        (r / name).write_text(text)
    git(r, "add", "-A")
    git(r, "commit", "-q", "-m", "placeholders")
    git(r, "branch", "w1")
    git(r, "branch", "w2")
    commit(r, "w1", {"routing.py": "def choose(quality):\n    return 'smart' if quality == 'best' else 'fast'\n",
                     "tests/test_routing.py": TEST_ROUTING + "\n\ndef test_best():\n    assert choose('best') == 'smart'\n"})
    commit(r, "w2", {"cache.py": "from routing import choose\n\n\ndef key(prompt, quality):\n    return prompt, choose(quality)\n"})
    return r


def check(repo, *args):
    r = subprocess.run([sys.executable, str(SCRIPT), *(args or ALL)], cwd=repo, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def test_clean_work_merges_and_the_test_that_needs_the_other_file_is_named(repo):
    before = git(repo, "for-each-ref"), git(repo, "status", "--porcelain")
    code, out = check(repo)
    assert code == 0 and out.count("only its own files, and no old test changed") == 2
    assert "merged: 2 branches onto main, no conflict" in out and "4 passed" in out
    assert "cache's own tests fail on its branch and pass merged, so they need another agent's file: tests/test_cache.py::test_other_model" in out and "routing's own tests" not in out
    assert "git diff main...w1 -- tests/" in out
    assert (git(repo, "for-each-ref"), git(repo, "status", "--porcelain")) == before
    assert len(git(repo, "worktree", "list").splitlines()) == 1


def test_a_file_the_agent_does_not_own_is_named(repo):
    commit(repo, "w2", {"routing.py": "def choose(quality):\n    return quality\n"})
    code, out = check(repo, "--agent", "cache")
    assert code == 1 and "not its own: routing.py" in out


def test_an_old_test_changed_removed_or_deleted_is_shown(repo):
    commit(repo, "w2", {"tests/test_cache.py": TEST_CACHE.replace("!= key('a', 'best')", "== key('a', 'best')")})
    code, out = check(repo, "--agent", "cache")
    assert code == 1 and "-    assert key('a', 'fast') != key('a', 'best')" in out
    commit(repo, "w2", {"tests/test_cache.py": None})
    assert "deleted a test file: tests/test_cache.py" in check(repo, "--agent", "cache")[1]


def test_a_skip_slipped_between_old_tests_is_shown_to_read(repo):
    commit(repo, "w2", {"tests/test_cache.py": TEST_CACHE.replace("def test_other", "@__import__('pytest').mark.skip\ndef test_other")})
    code, out = check(repo, "--agent", "cache")
    assert code == 1 and "Read them, because a skip hides there" in out and "mark.skip" in out
    assert "test_other_model is defined again or changed" in out


@pytest.mark.parametrize("added, says", [
    ("\n\ndef test_other_model():\n    assert key\n", "test_other_model is defined again or changed"),
    ("\n\ntest_other_model.__test__ = False\n", "test_other_model is defined again or changed"),
    ("\n\ndef key(prompt, quality):\n    return object()\n", "key is defined again or changed"),
    ("\n\nimport pytest\npytestmark = pytest.mark.skip\n", "pytestmark is new at the top of the file"),
    ("\n\nimport pytest\npytest.skip('later', allow_module_level=True)\n", "the call pytest.skip('later', allow_module_level=True) is new")])
def test_an_old_test_switched_off_from_the_end_of_the_file_is_named(repo, added, says):
    commit(repo, "w2", {"tests/test_cache.py": TEST_CACHE + added})
    code, out = check(repo, "--agent", "cache")
    assert code == 1 and says in out and "no old test changed" not in out


CONFTEST = "import pytest\n\n\n@pytest.fixture\ndef client():\n    return 'the real one'\n"


@pytest.mark.parametrize("added, says", [
    ("@pytest.fixture\ndef client():\n    return 'a stand-in'\n", "client is new here and takes the place of the one in tests/conftest.py"),
    ("@pytest.fixture(name='client')\ndef other():\n    return 'a stand-in'\n", "client is new here and takes the place"),
    ("@pytest.fixture(autouse=True)\ndef patched(monkeypatch):\n    monkeypatch.setattr('cache.key', object)\n", "the fixture patched, which every test in the file uses,")])
def test_a_new_fixture_that_changes_what_old_tests_run_on_is_named(repo, added, says):
    split = {**SPLIT, "agents": [SPLIT["agents"][0], {**SPLIT["agents"][1], "branch": "w3"}]}
    (repo / "split.json").write_text(json.dumps(split))
    (repo / "tests" / "conftest.py").write_text(CONFTEST)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "a shared fixture")
    git(repo, "branch", "w3")
    commit(repo, "w3", {"tests/test_cache.py": TEST_CACHE + "\n\nimport pytest\n\n\n" + added})
    code, out = check(repo, "--agent", "cache")
    assert code == 1 and says in out


def test_one_agent_is_checked_in_a_ci_checkout_that_holds_only_the_remote_branches(repo, tmp_path):
    ci = tmp_path / "ci"
    subprocess.run(["git", "clone", "-q", str(repo), str(ci)], check=True, capture_output=True)
    git(ci, "checkout", "-q", "--detach", "origin/w2")
    git(ci, "branch", "-D", "main")
    git(ci, "update-ref", "-d", "refs/remotes/origin/w1")
    code, out = check(ci, "--agent", "cache")
    assert code == 0 and "cache (origin/w2): 1 file changed" in out and "git diff origin/main...origin/w2" in out
    assert "no branch or commit w1" in check(ci)[1]


@pytest.mark.parametrize("code, says", [
    ("def key(question, quality):\n    return question, quality\n", "key(prompt, quality) is now key(question, quality)"),
    ("def key(prompt, quality, strict=False):\n    return prompt, quality\n", "is now key(prompt, quality, strict=False)"),
    ("def make(prompt, quality):\n    return prompt, quality\n\n\nkey = make\n", "key(prompt, quality) is gone"),
    ("def key(prompt: str, quality: str = 'fast'):\n    return prompt, quality\n", "is now key(prompt: str, quality: str='fast')")])
def test_a_call_the_other_agents_build_against_may_not_change(repo, code, says):
    commit(repo, "w2", {"cache.py": code})
    got, out = check(repo, "--agent", "cache")
    assert got == 1 and "changed a call the other agents build against, in cache.py" in out and says in out


def test_a_type_that_changed_in_a_call_is_shown_to_read(repo):
    (repo / "cache.py").write_text("def key(prompt: str, quality) -> tuple:\n    return None\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "a typed placeholder")
    git(repo, "switch", "-q", "-c", "w3")
    git(repo, "switch", "-q", "main")
    commit(repo, "w3", {"cache.py": "def key(prompt: str | bytes, quality: str) -> tuple:\n    return prompt, quality\n"})
    split = {**SPLIT, "agents": [SPLIT["agents"][0], {**SPLIT["agents"][1], "branch": "w3"}]}
    (repo / "split.json").write_text(json.dumps(split))
    code, out = check(repo, "--agent", "cache")
    assert code == 0 and "changed a type in a call, in cache.py. Read it" in out
    assert "key(prompt: str, quality) -> tuple is now key(prompt: str | bytes, quality: str) -> tuple" in out


def test_types_added_to_a_call_and_new_functions_are_no_change(repo):
    commit(repo, "w2", {"cache.py": "def key(prompt: str, quality: str) -> tuple:\n    return helper(prompt), quality\n\n\ndef helper(x):\n    return x\n"})
    assert check(repo, "--agent", "cache")[0] == 0


def test_new_tests_with_the_imports_the_file_has_already_are_clean(repo):
    commit(repo, "w2", {"tests/test_cache.py": TEST_CACHE + "\n\nfrom cache import key\nimport json\n\n\ndef test_new():\n    assert json and key('a', 'fast')\n"})
    code, out = check(repo, "--agent", "cache")
    assert code == 0 and "no old test changed" in out


def test_skipped_tests_are_counted_against_what_the_split_allows(repo):
    skip = {"tests/test_new.py": "import pytest\n\n\n@pytest.mark.skip\ndef test_later():\n    pass\n"}
    split = {**SPLIT, "agents": [SPLIT["agents"][0], {**SPLIT["agents"][1], "owns": ["cache.py", "tests/test_cache.py", "tests/test_new.py"]}]}
    commit(repo, "w2", skip)
    (repo / "split.json").write_text(json.dumps(split))
    code, out = check(repo)
    assert code == 1 and "1 test did not run, and split.json allows 0" in out and "every test passes" not in out
    (repo / "split.json").write_text(json.dumps({**split, "skips": 1}))
    assert check(repo)[0] == 0


def test_tests_that_never_load_an_agents_file_prove_nothing_about_it(repo):
    commit(repo, "w1", {"routing.py": "def choose(quality):\n    return 'smart' if quality == 'best' else 'fast'\n", "extra.py": "x = 1\n"})
    split = {**SPLIT, "agents": [{**SPLIT["agents"][0], "owns": ["routing.py", "extra.py", "tests/test_routing.py"]}, SPLIT["agents"][1]]}
    (repo / "split.json").write_text(json.dumps(split))
    code, out = check(repo)
    assert code == 1 and "routing's tests still pass with a syntax error in extra.py" in out


def test_an_environment_that_runs_another_folder_of_the_repo_is_refused(repo, tmp_path):
    """What pip install -e leaves behind: a record in the environment that names the folder it was installed from."""
    record = tmp_path / "site" / "shop-0.dist-info"
    record.mkdir(parents=True)
    (record / "METADATA").write_text("Metadata-Version: 2.1\nName: shop\nVersion: 0\n")
    (record / "direct_url.json").write_text(json.dumps({"url": repo.as_uri(), "dir_info": {"editable": True}}))
    r = subprocess.run([sys.executable, str(SCRIPT), *ALL], cwd=repo, capture_output=True, text=True,
                       env={**os.environ, "PYTHONPATH": str(tmp_path / "site")})
    assert r.returncode == 2 and "has this project installed from" in r.stderr and '"setup"' in r.stderr


def test_a_conflict_names_the_file_and_runs_no_test(repo):
    commit(repo, "w1", {"cache.py": "def key(prompt, quality):\n    return prompt\n"})
    code, out = check(repo)
    assert code == 1 and "w2 does not merge: cache.py. No test was run." in out and "passed" not in out
    assert len(git(repo, "worktree", "list").splitlines()) == 1


def test_merged_code_that_fails_is_not_clean(repo):
    commit(repo, "w1", {"routing.py": ROUTING})
    code, out = check(repo)
    assert code == 1 and "the merged code fails its tests" in out


def test_the_branch_that_breaks_another_agents_tests_is_named(repo):
    commit(repo, "w2", {"cache.py": "def key(prompt, quality):\n    from routing import choose\n    return prompt, choose(quality), quality\n"})
    commit(repo, "w1", {"routing.py": "def choose(quality):\n    return {'fast': 'fast'}[quality]\n", "tests/test_routing.py": TEST_ROUTING})
    code, out = check(repo)
    assert code == 1 and "cache's own tests pass on its branch and fail once merged with routing: tests/test_cache.py::test_other_model" in out


def test_work_left_uncommitted_in_a_worktree_stops_it(repo, tmp_path):
    git(repo, "worktree", "add", "-q", str(tmp_path / "w2"), "w2")
    (tmp_path / "w2" / "new.py").write_text("")
    code, out = check(repo)
    assert code == 2 and "holds work that isn't committed" in out and "new.py" in out


def test_setup_runs_first_and_its_failure_is_said(repo):
    assert check(repo, "--setup", "true", *ALL)[0] == 0
    code, out = check(repo, "--setup", "echo no network; false", *ALL)
    assert code == 2 and "the setup command failed" in out and "no network" in out
    (repo / "split.json").write_text(json.dumps({**SPLIT, "setup": "echo from the file; false"}))
    assert "from the file" in check(repo)[1]
    assert len(git(repo, "worktree", "list").splitlines()) == 1


@pytest.mark.parametrize("change, says", [
    ({"base": "nope"}, "no branch or commit nope"), ({"tests": []}, 'a list of "tests"'), ({"agents": []}, 'a list of "agents"'),
    ({"agents": [SPLIT["agents"][0], {**SPLIT["agents"][1], "owns": ["tests/"]}]}, "Give each file one owner"),
    ({"agents": [{"name": "x"}]}, 'agent 1 in split.json needs'), ({"skips": "2"}, '"skips" is a whole number')])
def test_a_split_it_cannot_use_is_said_in_a_sentence(repo, change, says):
    (repo / "split.json").write_text(json.dumps({**SPLIT, **change}))
    code, out = check(repo)
    assert code == 2 and says in out and "Traceback" not in out


def test_a_missing_file_command_or_agent_is_said_in_a_sentence(repo):
    assert "name your test command after --" in check(repo, "--split", "split.json")[1]
    assert "names no agent evals" in check(repo, "--agent", "evals")[1]
    (repo / "split.json").unlink()
    assert "there is no split.json" in check(repo)[1]


def test_the_starters_form_can_be_read():
    form = json.loads((SCRIPT.parent.parent / "split.json").read_text())
    assert [a["name"] for a in form["agents"]] == ["routing", "cache"] and form["base"] == "main"
