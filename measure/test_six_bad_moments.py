"""docs/six-bad-moments.md: its 2 commands run and print what the page prints, and each says so when its fault is gone. Offline."""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from measure import caller_leaves, slow_model

ROOT = Path(__file__).resolve().parent.parent
PAGE = (ROOT / "docs" / "six-bad-moments.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("name", ["slow_model", "caller_leaves"])
def test_the_command_ends_on_ok_and_prints_what_the_page_prints(name):
    r = subprocess.run([sys.executable, "-m", "measure." + name], cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.splitlines()[-1].startswith("OK: ") and f"```text\n{r.stdout}```" in PAGE


def test_caller_leaves_works_in_a_shell_that_sets_a_proxy():
    proxy = {name: "http://127.0.0.1:9" for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY")}  # nothing listens there
    r = subprocess.run([sys.executable, "-m", "measure.caller_leaves"], cwd=ROOT, env={**os.environ, **proxy, "no_proxy": "example.com"},
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr


def test_every_command_and_file_the_page_names_is_here():
    rows = re.findall(r"^\| (\d) \| .*$", PAGE, re.M)
    assert rows == list("123456")
    for module in re.findall(r"python -m (measure\.\w+)", PAGE):
        assert (ROOT / (module.replace(".", "/") + ".py")).is_file(), module
    for path in re.findall(r"python (\S+\.py)|\]\(\.\./([^)#]+)", PAGE):
        assert (ROOT / "".join(path)).exists(), path


SLOW, QUICK = slow_model.FAST, slow_model.STRONG
ONE = {"ended": [SLOW], "paid": 0.0002, "logged": 0.0002, "total": 0.0002}
LEFT_OUT = {"ended": [QUICK, SLOW], "paid": 0.0022, "logged": 0.002, "total": 0.002}


@pytest.mark.parametrize("before, overnight, says", [
    (ONE, LEFT_OUT, None),
    (ONE, {**LEFT_OUT, "logged": 0.0022, "total": 0.0022}, "no longer leaves the slow call out"),
    (ONE, {**LEFT_OUT, "logged": None}, "no longer leaves the slow call out"),
    (ONE, {**LEFT_OUT, "ended": [QUICK]}, "no longer runs both calls"),
    ({**ONE, "total": 0.0}, LEFT_OUT, "the code before the change"),
])
def test_the_slow_model_says_which_fault_is_gone(before, overnight, says):
    found = slow_model.missing(before, overnight)
    assert found == [] if says is None else len(found) == 1 and says in found[0]


HELD, GONE = (True, 1, True), (True, 0, False)


@pytest.mark.parametrize("rows, says", [
    ([HELD, GONE, HELD], None),
    ([HELD, HELD, HELD], "now leaves a log line or its cost"),
    ([HELD, (True, 1, False), HELD], "now leaves a log line or its cost"),
    ([HELD, GONE, GONE], "one who leaves a plain request"),
    ([GONE, GONE, HELD], "a caller who stays"),
    ([HELD, (False, 0, False), HELD], "no longer runs to its end"),
])
def test_the_caller_who_leaves_says_what_changed(rows, says):
    found = caller_leaves.missing(rows)
    assert found == [] if says is None else len(found) == 1 and says in found[0]


def test_caller_leaves_lets_no_connection_out():
    caller_leaves.stay_here("socket.connect", (None, ("127.0.0.1", 80)))
    with pytest.raises(OSError, match="nothing may leave"):
        caller_leaves.stay_here("socket.connect", (None, ("192.0.2.1", 443)))
