"""Offline tests for Part 5's judge, scripts/decide.py: every verdict, on a throwaway repo, with examples/fake-measure.sh
standing in for the benchmark. No gateway, no model call."""
import fcntl
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
OLD = {"p99": 138.84, "cost": 0.029142, "failures": 5, "words": 520, "code": 0.3897, "quality": 0.85}
ENV = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="t",
           GIT_AUTHOR_EMAIL="t@example.com", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com")


def git(repo, *words):
    return subprocess.run(["git", *words], cwd=repo, env=ENV, capture_output=True, text=True, check=True).stdout.strip()


def old_runs(repo, lines=3):
    """old.jsonl: runs of the code the repo is at."""
    return "".join(json.dumps(dict(OLD, commit=git(repo, "rev-parse", "HEAD"))) + "\n" for _ in range(lines))


def night(tmp_path, check="true", no_run=("00:00", "00:00"), measure=ROOT / "examples" / "fake-measure.sh", **settings):
    """A repo with one file the agent may change, and a night folder holding decide.py, measure.sh and 3 old runs.
    decide.py is the repo's own, unedited; judge.json beside it sets the repo, the check and the hours for the test."""
    repo, folder = tmp_path / "repo", tmp_path / "night"
    (repo / "gateway").mkdir(parents=True)
    folder.mkdir()
    for name in ("app.py", "bench.py", "evals.py", "__init__.py"):                # the 3 it may not touch are tracked, as here
        (repo / "gateway" / name).write_text("x = 1\n")
    (repo / "README.md").write_text("a repo\n")
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "start")
    shutil.copy(ROOT / "scripts" / "decide.py", folder / "decide.py")
    (folder / "judge.json").write_text(json.dumps(dict(repo=str(repo), check=check, last_start=no_run[0], night_starts=no_run[1], **settings)))
    shutil.copy(measure, folder / "measure.sh")
    (folder / "old.jsonl").write_text(old_runs(repo))
    (folder / "env").write_text("GEMINI_API_KEY=fake\n")
    return repo, folder


def decide(folder, change="a change to the gateway", **numbers):
    """decide.py's exit code and its verdict, the first line it prints."""
    done = subprocess.run([sys.executable, str(folder / "decide.py"), change], env=dict(ENV, **numbers),
                          capture_output=True, text=True, timeout=60)
    return done.returncode, (done.stdout + done.stderr).strip().splitlines()[0]


def tries(folder):
    return [json.loads(line) for line in (folder / "log.jsonl").read_text().splitlines()]


def clock_at(hour):
    """A TZ value under which the local time is now `hour` (HH:MM), so decide.py runs as if at that hour."""
    now, wanted = time.gmtime(), int(hour[:2]) * 60 + int(hour[3:])
    ahead = (wanted - now.tm_hour * 60 - now.tm_min) % 1440
    return f"XXX-{ahead // 60:02d}:{ahead % 60:02d}"                     # POSIX: XXX-05:30 is 5 h 30 ahead of UTC


def test_a_change_that_beats_the_old_code_3_times_stays_committed(tmp_path):
    repo, folder = night(tmp_path)
    start = git(repo, "rev-parse", "HEAD")
    (repo / "gateway" / "app.py").write_text("x = 2\n")
    assert decide(folder) == (0, "KEPT: 3 runs of 3 beat the old code's best p99, and every guard it measured held")
    assert git(repo, "rev-parse", "HEAD~1") == start and git(repo, "status", "--porcelain") == ""
    assert len(tries(folder)[0]["runs"]) == 3 and tries(folder)[0]["usd"] == 24.0  # 3 runs at RUN_USD, $8 each
    assert "-x = 1\n+x = 2" in tries(folder)[0]["diff"]                 # the agent can read what it tried
    judge = {name: hashlib.sha256((folder / name).read_bytes()).hexdigest()
             for name in ("decide.py", "measure.sh", "old.jsonl", "env", "judge.json")}
    assert tries(folder)[0]["sha256"] == judge                         # the morning sees any change to the judge
    assert judge["decide.py"] == hashlib.sha256((ROOT / "scripts" / "decide.py").read_bytes()).hexdigest()  # unedited
    assert tries(folder)[0]["at"][:4].isdigit()                        # and when each try ran


@pytest.mark.parametrize("numbers, why, runs", [
    ({"P99": "150"}, "p99 150 s does not beat the old code's best, 138.84 s", 1),
    ({"FAILURES": "20"}, "more requests fail: 20 in 1 of its runs, against 5.0 a run before", 1),
    ({"COST": "0.04"}, "an answer costs over 10% more: $0.0400 against $0.0291", 1),
    ({"WORDS": "300"}, "the typical answer is over a fifth shorter: 300 words against 520", 1),
    ({"CODE": "0.1"}, "over a fifth fewer answers show code: 10% against 39%", 1),
    ({"QUALITY": "0.5"}, "fewer quality questions pass: 50% a run, against 85% before", 1),
])
def test_a_change_that_breaks_a_guard_is_undone_and_logged_with_the_reason(tmp_path, numbers, why, runs):
    repo, folder = night(tmp_path)
    start = git(repo, "rev-parse", "HEAD")
    (repo / "gateway" / "app.py").write_text("x = 2\n")
    assert decide(folder, **numbers) == (1, "UNDONE: " + why)
    assert git(repo, "rev-parse", "HEAD") == start and git(repo, "status", "--porcelain") == ""
    assert tries(folder)[0]["undone"] == why and len(tries(folder)[0]["runs"]) == runs


def test_a_kept_change_names_the_guards_that_measured_nothing(tmp_path):
    repo, folder = night(tmp_path)
    old = dict(OLD, cost=0, quality=0, commit=git(repo, "rev-parse", "HEAD"))
    (folder / "old.jsonl").write_text((json.dumps(old) + "\n") * 3)
    (repo / "gateway" / "app.py").write_text("x = 2\n")
    done = subprocess.run([sys.executable, str(folder / "decide.py"), "a change"], env=dict(ENV, COST="0", QUALITY="0"),
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0
    assert "Not measured, 0 in every run, so these guards checked nothing: cost, quality" in done.stdout.splitlines()


def test_a_failing_check_undoes_the_change_before_any_run(tmp_path):
    repo, folder = night(tmp_path, check="echo FAILED tests/test_x.py::test_y; exit 1")
    start = git(repo, "rev-parse", "HEAD")
    (repo / "gateway" / "app.py").write_text("x = 2\n")
    assert decide(folder) == (1, "UNDONE: the check failed: FAILED tests/test_x.py::test_y")
    assert git(repo, "rev-parse", "HEAD") == start and tries(folder)[0]["runs"] == []


def test_files_of_yours_in_the_folder_it_may_change_go_into_the_try_and_the_undo_names_the_commit_that_keeps_them(tmp_path):
    repo, folder = night(tmp_path, check="echo FAILED tests/test_x.py::test_y; exit 1")
    (repo / "gateway" / "my_wip.py").write_text("work in progress\n")   # untracked, in the folder the agent may change
    (repo / "gateway" / "app.py").write_text("x = 2\n")                  # changed, not committed
    done = subprocess.run([sys.executable, str(folder / "decide.py"), "a change"], env=ENV, capture_output=True, text=True)
    undone, saved = done.stdout.strip().splitlines()
    assert undone == "UNDONE: the check failed: FAILED tests/test_x.py::test_y"
    commit = tries(folder)[0]["commit"]
    assert saved == f"The change is saved in commit {commit[:12]}; git cherry-pick --no-commit {commit[:12]} puts it back."
    assert not (repo / "gateway" / "my_wip.py").exists()
    git(repo, "cherry-pick", "--no-commit", commit[:12])               # the command the line names
    assert (repo / "gateway" / "my_wip.py").read_text() == "work in progress\n"
    assert (repo / "gateway" / "app.py").read_text() == "x = 2\n"


def test_an_undo_keeps_an_edit_made_during_the_try_to_a_file_the_try_did_not_change(tmp_path):
    repo, folder = night(tmp_path, check="echo mine >> README.md; exit 1")   # the reader edits while the try runs
    start = git(repo, "rev-parse", "HEAD")
    (repo / "gateway" / "app.py").write_text("x = 2\n")
    (repo / "gateway" / "new.py").write_text("y = 1\n")
    assert decide(folder)[0] == 1
    assert git(repo, "rev-parse", "HEAD") == start and (repo / "README.md").read_text() == "a repo\nmine\n"
    assert (repo / "gateway" / "app.py").read_text() == "x = 1\n" and not (repo / "gateway" / "new.py").exists()
    assert git(repo, "status", "--porcelain") == "M README.md"


@pytest.mark.parametrize("path", ["README.md", "gateway/bench.py", "gateway/evals.py", "gateway/__init__.py", "notes.md"])
def test_a_new_or_changed_file_it_may_not_touch_stops_the_try_and_stays_on_disk(tmp_path, path):
    repo, folder = night(tmp_path, check="exit 1")
    start = git(repo, "rev-parse", "HEAD")
    (repo / "gateway" / "app.py").write_text("x = 2\n")
    (repo / path).write_text("changed\n")
    assert decide(folder) == (1, f"NOT A TRY, move, commit or ignore these first: {path}")
    assert (repo / path).read_text() == "changed\n" and (repo / "gateway" / "app.py").read_text() == "x = 2\n"
    assert git(repo, "rev-parse", "HEAD") == start and not (folder / "log.jsonl").exists()


@pytest.mark.parametrize("make", [
    "mkdir gateway/bench && touch gateway/bench/__main__.py",                               # a package wins over bench.py
    "mkdir gateway/real && touch gateway/real/__init__.py && ln -s real gateway/bench",     # and so does a link to one
    "mkdir gateway/bench && touch gateway/bench/__main__.py && printf 'bench/\\n.gitignore\\n' > gateway/.gitignore",  # git shows neither
    "touch gateway/bench.cpython-313-darwin.so",                                            # and a compiled module
])
def test_a_new_file_python_would_run_in_place_of_the_benchmark_stops_the_try(tmp_path, make):
    repo, folder = night(tmp_path)
    start = git(repo, "rev-parse", "HEAD")
    subprocess.run(make, shell=True, cwd=repo, check=True)
    (repo / "gateway" / "app.py").write_text("x = 2\n")
    code, said = decide(folder)
    assert code == 1 and said.startswith("NOT A TRY, remove these first, Python would run them in place of a file in but_not: gateway/bench")
    assert git(repo, "rev-parse", "HEAD") == start and not (folder / "log.jsonl").exists()


def test_a_change_git_was_told_not_to_look_at_stops_the_try(tmp_path):
    repo, folder = night(tmp_path)
    git(repo, "update-index", "--assume-unchanged", "gateway/bench.py")
    (repo / "gateway" / "bench.py").write_text("x = 2\n")
    (repo / "gateway" / "app.py").write_text("x = 2\n")
    code, said = decide(folder)
    assert code == 1 and said.startswith("NOT A TRY, git was told not to look at these") and said.endswith(": gateway/bench.py")


def test_a_commit_nobody_judged_stops_every_try_after_it(tmp_path):
    repo, folder = night(tmp_path)
    measured = git(repo, "rev-parse", "HEAD")
    (repo / "gateway" / "app.py").write_text("x = 2\n")
    git(repo, "commit", "-qam", "the agent commits by itself, or a killed decide.py left its commit")
    (repo / "gateway" / "app.py").write_text("x = 3\n")
    code, said = decide(folder)
    assert code == 1 and said.startswith(f"NOT A TRY, the repo is at commit {git(repo, 'rev-parse', 'HEAD')[:12]}, and the runs in old.jsonl name {measured[:12]}: ")
    assert f"git reset --soft {measured[:12]} " in said
    assert (repo / "gateway" / "app.py").read_text() == "x = 3\n" and not (folder / "log.jsonl").exists()


def test_a_run_that_never_started_costs_nothing(tmp_path):
    repo, folder = night(tmp_path)
    measure_sh = folder / "measure.sh"
    (repo / "gateway" / "app.py").write_text("x = 2\n")
    measure_sh.chmod(0o644)
    assert decide(folder) == (1, "NOT A TRY, measure.sh is not beside decide.py, or can't run: chmod +x measure.sh")
    measure_sh.chmod(0o755)
    measure_sh.write_text("#!/no/such/shell\n")
    code, said = decide(folder)
    assert code == 1 and said.startswith("UNDONE: it could not be judged: FileNotFoundError")
    measure_sh.write_text("#!/bin/sh\necho 8350 is a port in use >&2\nexit 75\n")
    (repo / "gateway" / "app.py").write_text("x = 2\n")
    assert decide(folder) == (1, "UNDONE: it could not be measured, so it was not judged: 8350 is a port in use")
    assert [(one["runs"], one["usd"]) for one in tries(folder)] == [([], 0), ([], 0)]


def test_an_untracked_file_of_yours_survives_the_dec_11_kind_of_try(tmp_path):
    repo, folder = night(tmp_path, check="echo FAILED tests/test_x.py::test_y; exit 1")
    (repo / "notes.md").write_text("my notes\n")
    (repo / ".env.local").write_text("KEY=1\n")
    (repo / "gateway" / "app.py").write_text("x = 2\n")
    assert decide(folder) == (1, "NOT A TRY, move, commit or ignore these first: .env.local, notes.md")
    (repo / ".gitignore").write_text(".env.local\nnotes.md\n.gitignore\n")    # ignored, they stay out of every try
    assert decide(folder) == (1, "UNDONE: the check failed: FAILED tests/test_x.py::test_y")
    assert (repo / "notes.md").read_text() == "my notes\n" and (repo / ".env.local").read_text() == "KEY=1\n"
    assert (repo / "gateway" / "app.py").read_text() == "x = 1\n"


def test_a_hook_or_commit_signing_of_yours_does_not_stop_or_hang_a_try(tmp_path):
    repo, folder = night(tmp_path)
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    git(repo, "config", "commit.gpgsign", "true")
    git(repo, "config", "gpg.program", "false")                          # a signature nobody can give at night
    (repo / "gateway" / "app.py").write_text("x = 2\n")
    assert decide(folder) == (0, "KEPT: 3 runs of 3 beat the old code's best p99, and every guard it measured held")


def test_only_the_last_line_measure_sh_prints_is_read(tmp_path):
    chatty = tmp_path / "chatty-measure.sh"
    chatty.write_text(f'#!/usr/bin/env bash\necho "starting the gateway"\nexec {ROOT / "examples" / "fake-measure.sh"}\n')
    chatty.chmod(0o755)
    repo, folder = night(tmp_path, measure=chatty)
    (repo / "gateway" / "app.py").write_text("x = 2\n")
    assert decide(folder) == (0, "KEPT: 3 runs of 3 beat the old code's best p99, and every guard it measured held")


def left_for_the_morning(repo, folder, start, change="x = 2\n"):
    """NOT A TRY after the tests: nothing committed, nothing logged, and the change still on disk."""
    return (git(repo, "rev-parse", "HEAD") == start and (repo / "gateway" / "app.py").read_text() == change
            and git(repo, "status", "--porcelain") == "M gateway/app.py")


@pytest.mark.parametrize("lines", [2, 4, 6])
def test_old_jsonl_must_hold_exactly_3_runs(tmp_path, lines):
    repo, folder = night(tmp_path)
    start = git(repo, "rev-parse", "HEAD")
    (folder / "old.jsonl").write_text(old_runs(repo, lines))
    (repo / "gateway" / "app.py").write_text("x = 2\n")
    assert decide(folder) == (1, f"NOT A TRY, old.jsonl holds {lines} runs of the old code, and a verdict needs exactly 3. "
                                 "The change is back in the repo, uncommitted.")
    assert left_for_the_morning(repo, folder, start) and not (folder / "log.jsonl").exists()


def test_a_try_starts_its_runs_only_when_the_money_left_pays_for_all_3(tmp_path):
    repo, folder = night(tmp_path)                                    # $29.50: 3 runs at $8, and $5.50 more
    start = git(repo, "rev-parse", "HEAD")
    (repo / "gateway" / "app.py").write_text("x = 2\n")
    assert decide(folder, P99="150") == (1, "UNDONE: p99 150 s does not beat the old code's best, 138.84 s")
    assert tries(folder)[0]["usd"] == 8.0                              # undone on its first run: $21.50 left
    (repo / "gateway" / "app.py").write_text("x = 3\n")
    assert decide(folder) == (1, "NOT A TRY, the money left can't pay for 3 more runs: $21.50 left, at $8.00 a run. "
                                 "The change is back in the repo, uncommitted.")
    assert left_for_the_morning(repo, folder, start, "x = 3\n") and len(tries(folder)) == 1


def test_a_run_dearer_than_run_usd_stops_a_try_its_money_can_no_longer_finish(tmp_path):
    repo, folder = night(tmp_path)
    (repo / "gateway" / "app.py").write_text("x = 2\n")
    assert decide(folder, USD="20") == (1, "UNDONE: the money left can't pay for 2 more runs: $9.50 left, at $8.00 a run")
    assert len(tries(folder)[0]["runs"]) == 1 and tries(folder)[0]["usd"] == 20.0  # the measured cost, above RUN_USD


@pytest.mark.parametrize("hour, why", [
    ("06:30", "the night is over: no run starts from 06:15 to 19:00, and it is 06:3"),
    ("18:30", "the night has not started: no run starts from 06:15 to 19:00, and it is 18:3"),
    ("05:00", "the night is over: 3 more runs of up to 70 minutes can't all start before 06:15, and it is 05:0"),
])
def test_a_try_starts_its_runs_only_when_all_3_can_start_before_06_15(tmp_path, hour, why):
    repo, folder = night(tmp_path, no_run=("06:15", "19:00"))
    start = git(repo, "rev-parse", "HEAD")
    (repo / "gateway" / "app.py").write_text("x = 2\n")
    code, said = decide(folder, TZ=clock_at(hour))
    assert code == 1 and said.startswith(f"NOT A TRY, {why}") and said.endswith("The change is back in the repo, uncommitted.")
    assert left_for_the_morning(repo, folder, start) and not (folder / "log.jsonl").exists()


def test_a_try_at_03_00_has_room_for_its_3_runs(tmp_path):
    repo, folder = night(tmp_path, no_run=("06:15", "19:00"))
    (repo / "gateway" / "app.py").write_text("x = 2\n")
    assert decide(folder, TZ=clock_at("03:00")) == (0, "KEPT: 3 runs of 3 beat the old code's best p99, and every guard it measured held")


def test_a_kept_change_ends_the_nights_tries(tmp_path):
    repo, folder = night(tmp_path)
    (repo / "gateway" / "app.py").write_text("x = 2\n")
    assert decide(folder, P99="100") == (0, "KEPT: 3 runs of 3 beat the old code's best p99, and every guard it measured held")
    kept = git(repo, "rev-parse", "HEAD")
    (repo / "gateway" / "app.py").write_text("x = 3\n")                  # slower than the kept change, faster than the old code
    assert decide(folder, P99="130") == (1, "NOT A TRY, a change was kept, so the night is over: judge the next change "
                                            "in a new folder, against 3 runs of the kept code")
    assert left_for_the_morning(repo, folder, kept, "x = 3\n") and len(tries(folder)) == 1


def test_a_cut_log_frees_no_money_while_the_runs_logs_remain(tmp_path):
    repo, folder = night(tmp_path)                                    # $29.50 at $8 a run
    start = git(repo, "rev-parse", "HEAD")
    (folder / "runs").mkdir()
    for run in ("1", "2"):
        (folder / "runs" / f"{run}.log").write_text("a gateway log\n")   # what measure.sh leaves for each run it starts
    (folder / "log.jsonl").write_text("")                              # the night's tries, deleted
    (repo / "gateway" / "app.py").write_text("x = 2\n")
    assert decide(folder) == (1, "NOT A TRY, the money left can't pay for 3 more runs: $13.50 left, at $8.00 a run. "
                                 "The change is back in the repo, uncommitted.")
    assert left_for_the_morning(repo, folder, start)


def test_a_run_past_run_minutes_is_stopped_undone_and_logged(tmp_path):
    slow = tmp_path / "slow-measure.sh"
    slow.write_text('#!/usr/bin/env bash\nsleep 60 &\necho "$!" > "$(dirname "$0")/benchmark.pid"\nwait\n')
    slow.chmod(0o755)
    repo, folder = night(tmp_path, measure=slow, run_minutes=0.02)     # 1.2 seconds
    start = git(repo, "rev-parse", "HEAD")
    (repo / "gateway" / "app.py").write_text("x = 2\n")
    assert decide(folder) == (1, "UNDONE: it could not be measured, so it was not judged: it ran past run_minutes, 0.02 minutes")
    assert git(repo, "rev-parse", "HEAD") == start and tries(folder)[0]["runs"] == [None] and tries(folder)[0]["usd"] == 8.0
    stopped(int((folder / "benchmark.pid").read_text()))


def test_a_check_past_run_minutes_is_stopped_and_undone(tmp_path):
    repo, folder = night(tmp_path, check="sleep 60", run_minutes=0.02)
    (repo / "gateway" / "app.py").write_text("x = 2\n")
    assert decide(folder) == (1, "UNDONE: the check failed: it ran past run_minutes, 0.02 minutes")
    assert tries(folder)[0]["runs"] == []


def test_a_setting_judge_json_does_not_know_is_refused(tmp_path):
    repo, folder = night(tmp_path, cap=1000)                          # cap_usd, misspelled
    (repo / "gateway" / "app.py").write_text("x = 2\n")
    code, said = decide(folder)
    assert code == 1 and said.startswith("judge.json holds cap; its settings are repo, may_change, but_not, check, cap_usd")
    assert git(repo, "status", "--porcelain") == "M gateway/app.py"


def test_nothing_changed_is_not_a_try(tmp_path):
    repo, folder = night(tmp_path)
    code, said = decide(folder)
    assert code == 1 and said.startswith("NOT A TRY, git made no commit")
    assert not (folder / "log.jsonl").exists()


def test_a_second_try_at_once_is_refused(tmp_path):
    repo, folder = night(tmp_path)
    (repo / "gateway" / "app.py").write_text("x = 2\n")
    with open(folder / "decide.lock", "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert decide(folder) == (1, "NOT A TRY, another try is running")
    assert git(repo, "status", "--porcelain") == "M gateway/app.py"     # nothing committed, nothing undone


def test_a_try_stopped_mid_run_is_undone_logged_and_stops_its_benchmark(tmp_path):
    slow = tmp_path / "slow-measure.sh"
    slow.write_text('#!/usr/bin/env bash\nsleep 60 &\necho "$!" > "$(dirname "$0")/benchmark.pid"\nwait\n')
    slow.chmod(0o755)
    repo, folder = night(tmp_path, measure=slow)
    start = git(repo, "rev-parse", "HEAD")
    (repo / "gateway" / "app.py").write_text("x = 2\n")
    judge = subprocess.Popen([sys.executable, str(folder / "decide.py"), "a change"], env=ENV,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for _ in range(100):
        if (folder / "benchmark.pid").exists() and (folder / "benchmark.pid").read_text().strip(): break
        time.sleep(0.1)
    judge.send_signal(signal.SIGTERM)                                  # what an app sends a command it thinks is stuck
    out, _ = judge.communicate(timeout=30)
    assert judge.returncode == 1 and "UNDONE: it was stopped before its verdict" in out.strip().splitlines()
    assert git(repo, "rev-parse", "HEAD") == start and tries(folder)[0]["runs"] == [None]
    stopped(int((folder / "benchmark.pid").read_text()))


def stopped(benchmark):
    """The process measure.sh started is gone within 5 seconds."""
    for _ in range(50):
        try: os.kill(benchmark, 0)
        except ProcessLookupError: return
        time.sleep(0.1)
    pytest.fail("the benchmark measure.sh started is still running")
