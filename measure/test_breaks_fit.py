"""Every recorded break still finds the code it changes, once, in the build it is made on. Offline, no gateway started.

A break names a few lines of the gateway, so a change to the gateway can leave a break with nothing to change, and the
command that replays it then stops. Part 1's breaks are made on part-5, so they never follow today's code. Part 2's are made
twice, on today's code and on the build the agent had, so a rewritten one keeps its old text under `on_the_old_build`."""
import json
import subprocess
from pathlib import Path

import pytest

from measure import part1_rules, sweep

ROOT = Path(__file__).resolve().parent.parent


def at(commit, path):
    return subprocess.run(["git", "show", f"{commit}:{path}"], cwd=ROOT, capture_output=True, text=True, check=True).stdout


def today(path):
    return (ROOT / path).read_text(encoding="utf-8")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def on_the_old_build():
    return [{**b, "change": b.get("on_the_old_build", b["change"])} for b in read(sweep.BREAKS)]


@pytest.mark.parametrize("name, breaks, source", [
    ("Part 1's 62 on part-5's gateway", lambda: read(part1_rules.BREAKS), lambda path: at("part-5", path)),
    ("Part 2's 47 on today's gateway", lambda: read(sweep.BREAKS), today),
    ("Part 2's 47 on the agent's build", on_the_old_build, lambda path: at(sweep.FIXED_BUILD, path)),
    ("our 8 on today's gateway", lambda: read(sweep.OURS), today),
])
def test_each_break_finds_its_code_once(name, breaks, source):
    lost = [b["break"] for b in breaks() for c in b["change"] if source(b["file"]).count(c["find"]) != 1]
    assert lost == [], f"{name}: breaks {lost} no longer fit"
