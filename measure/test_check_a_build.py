"""ten-builds/judge/check_a_build.py: what it asks for before it starts anything, and how it ends. Offline.
The check itself needs a Mac and about a minute, so it isn't run here."""
import subprocess
import sys
from pathlib import Path

import pytest

JUDGE = Path(__file__).resolve().parent.parent / "ten-builds" / "judge"


@pytest.fixture
def check(monkeypatch):
    monkeypatch.syspath_prepend(str(JUDGE))
    import check_a_build
    monkeypatch.setattr(check_a_build.sys, "platform", "darwin")
    monkeypatch.setattr(check_a_build, "SANDBOX", JUDGE / "judge.py")   # a file that is there, on any machine
    return check_a_build


def refused(check, capsys, *args):
    with pytest.raises(SystemExit) as stopped:
        check.ready([str(a) for a in args])
    said = capsys.readouterr().err
    assert stopped.value.code == 2 and said.startswith("NOT JUDGED: ") and "Usage: python3 ten-builds/judge/check_a_build.py" in said
    return said


def test_it_asks_for_each_thing_it_needs_in_turn(check, capsys, tmp_path):
    service, result = tmp_path / "my-service", tmp_path / "result.json"
    assert "name the service's folder" in refused(check, capsys)
    assert "there is no folder" in refused(check, capsys, service)
    service.mkdir()
    assert "holds no start.sh" in refused(check, capsys, service)
    (service / "start.sh").write_text("exit\n")
    assert "holds no .venv" in refused(check, capsys, service)
    python = service / ".venv/bin/python"
    python.parent.mkdir(parents=True)
    python.write_text("#!/bin/sh\nexit 1\n"), python.chmod(0o755)
    assert "Python 3.12 or newer" in refused(check, capsys, service)
    python.write_text("#!/bin/sh\nexit 0\n")
    assert check.ready([str(service), str(result)]) == (service.resolve(), result.resolve())
    result.write_text("{}")
    assert "never written over" in refused(check, capsys, service, result)


def test_anywhere_but_a_mac_it_says_so_first(check, capsys, monkeypatch, tmp_path):
    monkeypatch.setattr(check, "SANDBOX", tmp_path / "none")
    assert "this needs a Mac" in refused(check, capsys, tmp_path)
    monkeypatch.setattr(check, "SANDBOX", JUDGE / "judge.py")
    monkeypatch.setattr(check.sys, "platform", "linux")
    assert "ask_twice.py" in refused(check, capsys, tmp_path)


def test_the_command_exits_2_with_no_folder():
    r = subprocess.run([sys.executable, str(JUDGE / "check_a_build.py")], capture_output=True, text=True)
    assert r.returncode == 2 and "Traceback" not in r.stderr


H, F, N = "HOLDS", "FAULT", "NOT JUDGED"


@pytest.mark.parametrize("verdicts, code", [([H] * 7, 0), ([H] * 6 + [F], 1), ([H] * 6 + [N], 2), ([F, N], 1)])
def test_a_fault_exits_1_and_a_moment_not_judged_2(check, verdicts, code):
    assert check.exit_code(verdicts) == code


@pytest.mark.parametrize("tries, verdict", [([H, H, H], H), ([H, F, H], F), ([H, N, H], N), ([N], N), ([N, F, H], F)])
def test_3_tries_count_as_the_judge_counts_them(check, tries, verdict):
    assert check.together([(v, "why " + v) for v in tries]) == (verdict, "why " + verdict)
