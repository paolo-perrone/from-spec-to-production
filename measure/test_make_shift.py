"""Tests of starter/scripts/make_shift.sh, on a made-up repo of 2 files: the folders a shift needs when the ticket's done command
fails today, and a stop that makes nothing when it already passes."""
import re
import subprocess
from pathlib import Path

import pytest

STARTER = Path(__file__).resolve().parent.parent / "starter"
SCRIPT = STARTER / "scripts" / "make_shift.sh"
TICKET = "Job: make answer() return 2.\n\nDone command: `python3 test_app.py`\n"


def git(repo, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=repo, check=True,
                          capture_output=True, text=True).stdout


def make(cwd, *args):
    r = subprocess.run(["bash", str(SCRIPT), *args], cwd=cwd, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


@pytest.fixture
def here(tmp_path):
    """A folder with the reader's repo, its ticket and its rules, with a space in the repo's name."""
    repo = tmp_path / "their repo"
    repo.mkdir()
    (repo / "app.py").write_text("def answer():\n    return 1\n")
    (repo / "test_app.py").write_text("import app\nassert app.answer() == 2, 'answer() is not 2'\n")
    git(repo, "init", "-q", "-b", "trunk")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "start")
    (tmp_path / "ticket.txt").write_text(TICKET)
    (tmp_path / "rules.md").write_text("1. answer() is never negative.\n")
    return tmp_path


def test_a_ticket_that_fails_today_gets_the_folders_and_a_shift_file_that_names_them(here):
    code, out = make(here, "their repo", "ticket.txt", "rules.md", "shift-1")
    assert code == 0, out
    to = (here / "shift-1").resolve()
    assert "AssertionError: answer() is not 2" in out and f"made {to} from" in out
    b, c = to / "builder", to / "checker"
    assert (b / "app.py").read_text() == (here / "their repo" / "app.py").read_text()
    assert (b / ".agents/skills/builder/SKILL.md").read_bytes() == (STARTER / "builder/SKILL.md").read_bytes()
    assert (b / "ticket.txt").read_text() == TICKET and (b / "rules.md").read_text() == (here / "rules.md").read_text()
    assert git(b, "status", "--short") == "" and git(b, "diff", "--stat", "main") == ""
    assert "ticket.txt" in git(b, "ls-tree", "-r", "--name-only", "main")
    assert (c / ".agents/skills/checker/SKILL.md").read_bytes() == (STARTER / "checker/SKILL.md").read_bytes()
    assert (c / "rules.md").read_text() == (here / "rules.md").read_text()
    assert sorted(p.name for p in (c / "read").iterdir()) == ["ticket.txt"] and (c / "read/ticket.txt").read_text() == TICKET
    assert list((to / "answers").iterdir()) == []
    shift = (to / "shift.txt").read_text()
    assert "SHIFT" not in shift and not any(line.startswith("#") for line in shift.splitlines())
    for path in re.findall(re.escape(str(to)) + r"(/[\w/]+)", shift):
        assert (to / path.lstrip("/")).is_dir(), path
    said = " ".join(shift.split())
    assert "the rules are in rules.md" in said and "read/ticket.txt is the ticket" in said and "SPEC.md" not in said
    code, out = make(here, "their repo", "ticket.txt", "rules.md", "shift-1")
    assert code == 1 and "shift-1 exists: name a new folder" in out


def test_a_ticket_whose_done_command_passes_today_stops_and_makes_nothing(here):
    (here / "ticket.txt").write_text(TICKET.replace("python3 test_app.py", "python3 -c 'import app'"))
    code, out = make(here, "their repo", "ticket.txt", "rules.md", "shift-1")
    assert code == 1 and "The done command already passes on" in out and "Nothing was made." in out
    assert not (here / "shift-1").exists()


def test_a_ticket_with_no_done_command_or_a_repo_that_holds_a_ticket_is_refused(here):
    (here / "ticket.txt").write_text("Job: make answer() return 2.\n")
    code, out = make(here, "their repo", "ticket.txt", "rules.md", "shift-1")
    assert code == 1 and 'has no line that starts "Done command:"' in out
    (here / "ticket.txt").write_text(TICKET)
    (here / "their repo" / "ticket.txt").write_text(TICKET)
    git(here / "their repo", "add", "-A")
    git(here / "their repo", "commit", "-q", "-m", "a ticket")
    code, out = make(here, "their repo", "ticket.txt", "rules.md", "shift-1")
    assert code == 1 and "holds ticket.txt already" in out and not (here / "shift-1").exists()
