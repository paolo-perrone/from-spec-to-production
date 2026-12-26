"""Tests of starter/scripts/make_shift.sh, on a made-up repo of 2 files: the folders a shift needs when the ticket's done command
fails today, and a stop that makes nothing when it already passes, can't start, tests the reader's own repo or rests on a log the builder
would not have."""
import json
import os
import re
import subprocess
import sys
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


def test_a_done_command_that_cannot_start_in_the_builders_folder_makes_nothing(here):
    (here / "ticket.txt").write_text(TICKET.replace("python3 test_app.py", ".venv/bin/python test_app.py"))
    code, out = make(here, "their repo", "ticket.txt", "rules.md", "shift-1")
    assert code == 1 and "The done command can't start in the builder's folder" in out and "--setup" in out
    assert not (here / "shift-1").exists()


def test_a_done_command_that_names_a_test_nobody_wrote_makes_nothing(here):
    (here / "ticket.txt").write_text(TICKET.replace("python3 test_app.py", f"{sys.executable} -m pytest -q test_missing.py"))
    code, out = make(here, "their repo", "ticket.txt", "rules.md", "shift-1")
    assert code == 1 and "The done command runs no test" in out and not (here / "shift-1").exists()


def test_the_error_is_shown_and_the_whole_output_kept(here):
    (here / "their repo" / "test_app.py").write_text("import sys, traceback\ntry:\n    import nobody_wrote_this\nexcept ImportError:\n    traceback.print_exc()\n"
                                                     "print('3 did not pass\\n' * 9)\nsys.exit(1)\n")
    git(here / "their repo", "commit", "-qam", "a test that can't import")
    code, out = make(here, "their repo", "ticket.txt", "rules.md", "shift-1")
    assert code == 0 and "ModuleNotFoundError: No module named 'nobody_wrote_this'" in out, out
    assert (here / "shift-1" / "done-command-today.txt").read_text().count("3 did not pass") == 9


def test_setup_installs_what_the_done_command_needs_and_stays_out_of_the_diff(here):
    (here / "ticket.txt").write_text(TICKET.replace("python3 test_app.py", ".venv/bin/python test_app.py"))
    setup = 'mkdir -p .venv/bin && ln -s "$(command -v python3)" .venv/bin/python'
    code, out = make(here, "--setup", setup, "their repo", "ticket.txt", "rules.md", "shift-1")
    assert code == 0, out
    b = here / "shift-1" / "builder"
    assert "AssertionError: answer() is not 2" in out and git(b, "status", "--short") == "" and git(b, "diff", "main") == ""
    (b / "app.py").write_text("def answer():\n    return 2\n")
    assert subprocess.run([".venv/bin/python", "test_app.py"], cwd=b).returncode == 0
    code, out = make(here, "--setup", "echo x >> app.py", "their repo", "ticket.txt", "rules.md", "shift-2")
    assert code == 1 and "changed a file your repo holds" in out and not (here / "shift-2").exists()


def test_the_checkers_diff_shows_the_outer_function_whatever_gitattributes_says(here):
    repo = here / "their repo"
    (repo / "app.py").write_text("def app():\n    def count():\n        return 'the count'\n\n" + "    # a line\n" * 9
                                 + "\n    def answer():\n        x = 1\n        return x\n    return answer()\n\n\ndef answer():\n    return app()\n")
    (repo / ".gitattributes").write_text("*.py diff=python\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "nested")
    code, out = make(here, "their repo", "ticket.txt", "rules.md", "shift-1")
    assert code == 0, out
    for folder, whole in ((repo, False), (here / "shift-1" / "builder", True)):
        (folder / "app.py").write_text((folder / "app.py").read_text().replace("x = 1", "x = 2"))
        assert ("the count" in git(folder, "diff", "-W")) is whole


def test_a_python_that_takes_its_code_from_the_readers_repo_is_refused(here, monkeypatch):
    repo = here / "their repo"
    env = here / "env"
    made = subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(env)], capture_output=True, text=True)
    assert made.returncode == 0, made.stderr
    info = next(env.glob("lib/python*/site-packages")) / "their-1.0.dist-info"    # what pip install -e leaves there
    info.mkdir()
    (info / "METADATA").write_text("Metadata-Version: 2.1\nName: their\nVersion: 1.0\n")
    (info / "direct_url.json").write_text(json.dumps({"url": repo.as_uri(), "dir_info": {"editable": True}}))
    monkeypatch.setenv("PATH", f"{env / 'bin'}:{os.environ['PATH']}")
    code, out = make(here, "their repo", "ticket.txt", "rules.md", "shift-1")
    assert code == 1 and "would test your repo and never the builder's change" in out and not (here / "shift-1").exists()
    (info / "direct_url.json").write_text(json.dumps({"url": here.joinpath("another").as_uri(), "dir_info": {"editable": True}}))
    code, out = make(here, "their repo", "ticket.txt", "rules.md", "shift-1")
    assert code == 0, out


def test_a_log_the_ticket_rests_on_has_to_be_in_the_builders_folder(here):
    repo = here / "their repo"
    (repo / ".gitignore").write_text("logs/\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "ignore the logs")
    (repo / "logs").mkdir()
    (repo / "logs" / "run.jsonl").write_text("{}\n")
    ticket = TICKET.replace("\n\nDone", "\n\nWhat users lose, with the path of the file that shows it: 3 of 9 requests, counted in logs/run.jsonl.\n\nDone")
    (here / "ticket.txt").write_text(ticket)
    code, out = make(here, "their repo", "ticket.txt", "rules.md", "shift-1")
    assert code == 1 and "the builder would not have: logs/run.jsonl" in out and not (here / "shift-1").exists()
    code, out = make(here, "--with", "logs/run.jsonl", "their repo", "ticket.txt", "rules.md", "shift-1")
    assert code == 0, out
    b = here / "shift-1" / "builder"
    assert (b / "logs/run.jsonl").read_text() == "{}\n" and git(b, "status", "--short") == ""
    code, out = make(here, "--with", "../ticket.txt", "their repo", "ticket.txt", "rules.md", "shift-2")
    assert code == 1 and "from the top folder of your repo" in out
