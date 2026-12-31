"""docs/ready.md, run as a reader runs it: its scripts and commands are taken from the page and run in an empty folder beside
the course's. No model is called. Every expected answer was worked out by hand before the page's code ran.
"""
import json
import re
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from measure.test_part4_tools import free_port

ROOT = Path(__file__).resolve().parents[1]
BLOCKS = [m[1] for m in re.finditer(r"(?ms)^```\w*\n(.*?)^```$", (ROOT / "docs" / "ready.md").read_text())]


def block(start):
    """The one block of the page that starts with ``start``."""
    found = [b for b in BLOCKS if b.startswith(start)]
    assert len(found) == 1, f"{len(found)} blocks start with {start!r}"
    return found[0]


@pytest.fixture
def mine(tmp_path):
    """The reader's own folder, beside a clone of the course with its install."""
    course = tmp_path / "from-spec-to-production"
    (course / ".venv" / "bin").mkdir(parents=True)
    for one in ROOT.iterdir():
        if one.name != ".venv":
            (course / one.name).symlink_to(one)
    python = course / ".venv" / "bin" / "python"
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    python.chmod(0o755)
    folder = tmp_path / "my-service"
    folder.mkdir()
    for name in ("ready.py", "bar.json"):
        (folder / name).write_text((ROOT / name).read_text())
    (folder / "beside.sh").write_text(block("# bash beside.sh"))
    return folder


def shell(folder, commands):
    return subprocess.run(["bash", "-c", "course=../from-spec-to-production\n" + commands], cwd=folder, capture_output=True, text=True)


def waits(folder, log, *forms, python=sys.executable):
    """The log's waits, by the page's to_waits.py with ``forms[0]`` in place of its wait and ``forms[1]`` at its end."""
    script = block("import json, sys\n\ndef wait(line):")
    start, end = script.index("def wait"), script.index("for line in")
    (folder / "to_waits.py").write_text(script[:start] + forms[0] + "\n" + script[end:] + "".join(forms[1:]))
    (folder / "my.log").write_text("".join((x if isinstance(x, str) else json.dumps(x)) + "\n" for x in log))
    out = subprocess.run([python, "to_waits.py"], cwd=folder, stdin=open(folder / "my.log"), capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return [json.loads(line)["first_s"] for line in out.stdout.splitlines()]


def wait_form(holding):
    found = [b for b in BLOCKS if "def wait(line):" in b and holding in b]
    assert len(found) == 1
    return found[0]


# Step 3

NOISE = ["INFO:     Started server process", "", "12", "null", '["a", "list"]']


def test_a_json_log_with_a_banner_other_lines_and_preflights_gives_one_wait_per_question(mine):
    ask = {"path": "/api/ask", "method": "POST"}
    log = NOISE + [{"event": "startup"}, {"path": "/healthz", "method": "GET", "status": 200, "ms": 1},
                   {**ask, "method": "OPTIONS", "status": 204, "ms": 1}, {**ask, "status": 200, "ms": 8200},
                   {**ask, "method": "OPTIONS", "status": 204, "ms": 1}, {**ask, "status": 503, "ms": 40}]
    assert waits(mine, log, wait_form('r["ms"]')) == [8.2, None]


def test_an_nginx_log_counts_an_answer_the_person_left_as_lost_and_skips_preflights_and_old_lines(mine):
    ask = {"path": "/api/ask", "method": "POST", "status": 200, "done": "OK"}
    log = ['127.0.0.1 - - [25/Dec/2026:19:00:00 +0000] "POST /api/ask HTTP/1.1" 200 31', {**ask, "method": "OPTIONS", "status": 204, "seconds": 0.001},
           {**ask, "seconds": 3.024}, {**ask, "seconds": 1.002, "done": ""}, {**ask, "status": 502, "seconds": 0.002}]
    assert waits(mine, log, wait_form('r["done"]')) == [3.024, None, None]


def test_a_cloud_run_line_holds_a_status_and_a_time(mine):
    assert waits(mine, ["200\t8.213s", "504\t300.001s"], wait_form('rstrip("s")')) == [8.213, None]


APPLES = "/usr/bin/python3"  # 3.9 on a Mac, where a time with 1, 2, 4 or 5 digits after the second is not read as it is


@pytest.mark.parametrize("python", [sys.executable, pytest.param(APPLES, marks=pytest.mark.skipif(not Path(APPLES).exists(), reason="no such Python"))])
def test_a_question_and_its_answer_on_2_lines_are_joined_and_a_failed_or_missing_answer_is_lost(mine, python):
    def line(event, id, second, **more):
        return {"event": event, "id": id, "time": f"2026-12-25T10:00:{second}Z", **more}

    ask, done = {"path": "/api/ask", "method": "POST"}, {"status": 200}
    log = NOISE + [
        line("answered", "before the log", "00", **done),
        line("asked", "a", "01", **ask), line("asked", "b", "02.50000", **ask), line("answered", "b", "04.123456789", **done),
        line("asked", "health", "04", path="/healthz", method="GET"), line("answered", "health", "04", **done),
        line("asked", "preflight", "04", path="/api/ask", method="OPTIONS"), line("answered", "preflight", "04", status=204),
        line("asked", "failed", "04.1", **ask), line("answered", "failed", "04.2", status=500),
        {**line("asked", "logging", "", **ask), "time": "2026-12-25 10:00:01,123"},  # as Python's own logging writes it
        {**line("answered", "logging", "", **done), "time": "2026-12-25 10:00:03,623"},
        {**line("asked", "offset", "", **ask), "time": "2026-12-25T11:00:01.5+0100"}, line("answered", "offset", "05", **done),
        line("asked", "no answer", "05", **ask), line("answered", "a", "09", **done), {"time": "2026-12-25T10:00:10Z"}]
    got = waits(mine, log, block("import re\nfrom datetime import datetime"), block("for _ in asked:"), python=python)
    assert got == [pytest.approx(1.623456), None, pytest.approx(2.5), 3.5, 8.0, None]


# Step 5

def ports(text, live, copy):
    return re.sub(r"\b840[12]\b", str(copy), text.replace("8400", str(live)))


def test_step_5_twice_in_one_folder_the_second_time_with_a_broken_copy(mine):
    """The second verdict is the second run's own. 2 equal copies get REPLACE or, by chance, KEEP: up to 1 time in 20."""
    (mine / "bar.json").write_text('{"in 0.05 s": [0.5, 0.05], "answered": [0.9, null]}')  # the reader's own bar
    live, copy = free_port(), free_port()
    first = block("python3 $course/examples/ask_service.py 8400")
    second = block("sed -e 's/Paris").replace("8402", "8401")
    out = shell(mine, ports(first, live, copy) + "wait $copy 2>/dev/null\necho SECOND\n" + ports(second, live, copy))
    one, two = out.stdout.split("SECOND\n")
    assert "REFUSED" not in out.stderr and "STOPPED" not in out.stderr, out.stderr
    assert one.count("answered: 189 of 200 MET") == 2 and "starts in 10 s" not in one
    assert one.splitlines()[-1] in ("REPLACE", "KEEP THE OLD ONE")
    assert "HOLDS   right answers: 0 of the 2" in one and "HOLDS   lost answers: 11 of 203 before, 11 of 203 now" in one
    assert two.splitlines()[-1] == "KEEP THE OLD ONE"
    assert "slower on 189 of the 189" in two and "FAILS   right answers: 1 of the 2" in two


class Counting:
    """A made-up service that counts its questions. ``fails`` turns each one away with that status; ``cached`` answers each from
    a cache."""

    def __init__(self, seconds=0.2, fails=None, cached=False):
        self.asked, count = 0, threading.Lock()

        class Handler(BaseHTTPRequestHandler):
            def do_POST(handler):
                handler.rfile.read(int(handler.headers["content-length"]))
                with count:
                    self.asked += 1
                time.sleep(seconds)
                data = json.dumps({"answer": "Paris.", "cached": cached}).encode()
                handler.send_response(fails or 200)
                handler.send_header("content-length", str(len(data)))
                handler.end_headers()
                handler.wfile.write(data)

            def log_message(handler, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.handle_error = lambda *_: None  # a run that is stopped hangs up
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def settled(self):
        """How many questions it got, once no more can be on their way."""
        time.sleep(1)
        before = self.asked
        time.sleep(1.5)
        assert self.asked == before, "it is still being asked"
        return before


def stopped(done, why):
    assert done.returncode == 2 and "REPLACE" not in done.stdout and "KEEP" not in done.stdout
    assert "STOPPED" in done.stderr and why in done.stderr, done.stderr


def test_a_copy_that_is_down_costs_the_live_service_no_question(mine):
    live = Counting()
    stopped(shell(mine, f"bash beside.sh one {live.url} http://127.0.0.1:{free_port()}"), "nothing answers at")
    assert live.settled() == 0


def test_a_forgotten_address_a_used_name_and_no_readable_bar_cost_no_question(mine):
    live, copy = Counting(), Counting()
    stopped(shell(mine, f"bash beside.sh one {live.url}"), "the copy's address")
    (mine / "runs").mkdir()
    (mine / "runs" / "used-live.txt").touch()
    stopped(shell(mine, f"bash beside.sh used {live.url} {copy.url}"), "Give this run a new name")
    for bar in ('{"every request": [1, null]}', '{"in 1 s": [0.5, "1"]}', '{"in 1 s": ["0.5", 1]}', '{"in 1 s": [0.5'):
        (mine / "bar.json").write_text(bar)
        stopped(shell(mine, f"bash beside.sh one {live.url} {copy.url}"), "ready.py can't read bar.json")
    (mine / "bar.json").write_text((ROOT / "bar.json").read_text())
    stopped(shell(mine, f"bash beside.sh one {live.url} {copy.url.removeprefix('http://')}"), "needs http://")
    (mine / "bar.json").unlink()
    stopped(shell(mine, f"bash beside.sh one {live.url} {copy.url}"), "ready.py can't read bar.json")
    assert live.settled() == copy.settled() == 0


@pytest.mark.parametrize("broken", [{"fails": 503}, {"fails": 429}, {"fails": 422}, {"fails": 307}, {"cached": True}])
def test_a_copy_that_fails_or_answers_from_a_cache_stops_the_live_side_too(mine, broken):
    live, copy = Counting(), Counting(**broken)
    stopped(shell(mine, f"bash beside.sh one {live.url} {copy.url}"), "the run on the copy side didn't finish")
    assert 0 < live.settled() < 100 and copy.settled() < 30  # of 203


def test_a_live_side_that_fails_stops_the_copy_too(mine):
    live, copy = Counting(fails=503), Counting()
    stopped(shell(mine, f"bash beside.sh one {live.url} {copy.url}"), "the run on the live side didn't finish")
    assert live.settled() < 30 and copy.settled() < 100


def pressed_ctrl_c(mine, live, copy, when):
    """(what each side was asked, what the terminal said) after a reader types Ctrl-C once ``when()`` holds.

    The key is typed on a terminal. A script's background jobs don't hear it, and only a terminal that closes would end them, so a
    shell keeps this one open until the questions are counted, for 30 seconds at most. The terminal ends by itself after 90, so a
    test that fails leaves nothing running."""
    typed = f"bash beside.sh one {live.url} {copy.url}; echo BACK; read -r -t 30 line"
    run = subprocess.Popen([sys.executable, "-c", "import pty, signal, sys; signal.alarm(90); pty.spawn(sys.argv[1:])", shutil.which("bash"), "-c", typed],
                           cwd=mine, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    until = time.time() + 30
    while not when() and time.time() < until:
        time.sleep(0.05)
    run.stdin.write(b"\x03")
    run.stdin.flush()
    said = ""
    while "BACK" not in said and (line := run.stdout.readline()):
        said += line.decode()
    assert "BACK" in said, said
    counted = live.settled(), copy.settled()
    assert run.poll() is None, "the terminal closed before the count"
    run.stdin.write(b"\n")
    run.stdin.flush()
    said += run.stdout.read().decode()
    assert "STOPPED: no verdict." in said and "REPLACE" not in said and "KEEP" not in said
    return counted, said


def test_ctrl_c_stops_both_sides_while_the_terminal_stays_open(mine):
    live, copy = Counting(), Counting()
    counted, said = pressed_ctrl_c(mine, live, copy, lambda: min(live.asked, copy.asked) >= 10)
    assert all(10 <= n < 100 for n in counted), (counted, said)


def test_a_copy_that_never_answers_shows_as_a_count_that_comes_once_and_ctrl_c_ends_it(mine):
    live, copy = Counting(), Counting(seconds=120)
    (live_asked, copy_asked), said = pressed_ctrl_c(mine, live, copy, lambda: live.asked >= 50)
    assert said.count("20 of 203 requests") == said.count("40 of 203 requests") == 1, said
    assert 50 <= live_asked < 120 and copy_asked == 5, (live_asked, copy_asked)


def test_a_finished_run_is_read_again_by_a_mended_bar_and_asks_nothing(mine):
    live, copy = Counting(seconds=0.01), Counting(seconds=0.01)
    first = shell(mine, f"bash beside.sh new-version {live.url} {copy.url}")
    assert "REFUSED" not in first.stderr and "STOPPED" not in first.stderr, first.stderr
    asked = live.settled(), copy.settled()
    (mine / "bar.json").write_text('{"mended": [0.9, 20]}')
    again = shell(mine, block("python3 ready.py bar.json runs/new-version-live-waits.jsonl"))
    assert again.stdout == "mended: 200 of 200 MET\n" * 2 and (live.settled(), copy.settled()) == asked
