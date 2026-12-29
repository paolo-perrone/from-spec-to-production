"""scripts/before_push.py stops a real push to a folder that stands in for GitHub, with a path or a gap planted in it. Offline."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MINE = "/Users/" + "somebody/Desktop/notes"  # in 2 pieces, so the search doesn't find this file
A_GAP = "[" + "GAP: the link]"


def git(repo, *args, code=0):
    r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args], cwd=repo,
                       capture_output=True, text=True)
    assert code is None or r.returncode == code, r.stdout + r.stderr
    return r


@pytest.fixture
def repo(tmp_path):
    """A repo with one public commit, the hook turned on, and a bare folder in GitHub's place."""
    git(tmp_path, "init", "-q", "--bare", "github")
    there = tmp_path / "repo"
    git(tmp_path, "init", "-q", "-b", "main", str(there))
    for name in (".githooks/pre-push", "scripts/before_push.py"):
        (there / name).parent.mkdir()
        shutil.copy(ROOT / name, there / name)
    git(there, "config", "core.hooksPath", ".githooks")
    git(there, "remote", "add", "origin", str(tmp_path / "github"))
    commit(there, "README.md", "a page\n")
    git(there, "push", "-q", "origin", "main")
    return there


def commit(repo, name, text, message="a change"):
    path = repo / name
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(text if isinstance(text, bytes) else text.encode())
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)


def refused(repo, *what):
    """A push of these must fail, name the reason and leave the remote as it was."""
    before = git(repo, "ls-remote", "origin").stdout
    r = git(repo, "push", "-q", "origin", *what, code=None)
    assert r.returncode != 0 and "NOT READY: the push is stopped" in r.stdout + r.stderr
    assert git(repo, "ls-remote", "origin").stdout == before
    return r.stdout + r.stderr


@pytest.mark.parametrize("name, text", [
    ("notes.txt", f"line 1\nopen {MINE}\n"),
    ("a name with spaces é.md", f"[a link](file://{MINE})"),
    ("schedule.json", json.dumps({"folder": MINE}).replace("/", "\\/")),
    ("drawing.png", b"\x89PNG\x00\xff" + MINE.encode() + b"\x00\n"),
])
def test_a_planted_path_stops_the_push(repo, name, text):
    commit(repo, name, text)
    said = refused(repo, "main")
    assert "a path of this Mac, in 1 line:" in said and name in said


def test_a_planted_gap_stops_the_push(repo):
    commit(repo, "docs/page.md", f"a page\n\nmore {A_GAP}\n")
    said = refused(repo, "main")
    assert "a gap, in 1 line:" in said and "docs/page.md:3: more " + A_GAP in said


def test_a_path_taken_out_by_a_later_commit_still_stops_the_push(repo):
    commit(repo, "notes.txt", MINE)
    commit(repo, "notes.txt", "clean")
    assert "send the last files as one new commit" in refused(repo, "main")
    git(repo, "switch", "-q", "-c", "one", "origin/main")  # the last files as one commit go through
    git(repo, "checkout", "main", "--", ".")
    git(repo, "commit", "-q", "-m", "one commit")
    git(repo, "push", "-q", "origin", "one")


def test_a_path_in_a_message_and_a_tag_on_an_old_commit_stop_the_push(repo):
    commit(repo, "a.txt", "a", message=f"from {MINE}")
    assert "its message" in refused(repo, "main")
    git(repo, "tag", "-a", "-m", "a part", "part-9")
    git(repo, "switch", "-q", "-c", "clean", "origin/main")
    refused(repo, "part-9")


def test_a_path_the_remote_holds_already_is_still_named(repo):
    commit(repo, "notes.txt", MINE)
    git(repo, "push", "-q", "--no-verify", "origin", "main")
    assert "a path of this Mac, in 1 line:" in refused(repo, "main:again")


def test_a_gap_that_was_filled_and_a_placeholder_go_through(repo):
    commit(repo, "page.md", A_GAP)
    commit(repo, "page.md", "filled, from /Users/you/notes\n")
    git(repo, "push", "-q", "origin", "main")
    git(repo, "push", "-q", "origin", "main:old")
    git(repo, "push", "-q", "origin", "--delete", "old")


def test_by_hand_and_in_ci_it_reads_the_last_commit(repo):
    run = lambda *args: subprocess.run(["python3", "scripts/before_push.py", *args], cwd=repo, capture_output=True, text=True)
    assert run().returncode == 0 and run().stdout == "OK: no path of a Mac and no gap in 1 commit\n"
    commit(repo, "page.md", f"{MINE}\n{A_GAP}\n")
    assert run().returncode == 1 and "a path of this Mac, in 1 line:" in run().stdout and "a gap, in 1 line:" in run().stdout
    assert run("HEAD~1").returncode == 0
    assert run("no-such-commit").returncode == 1
