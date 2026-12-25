"""The 3 agents' own counts of Part 3 (results/part3-agent-reports.md) against ours (docs/part-3-breaks.md), row by row."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPORTS = (ROOT / "results" / "part3-agent-reports.md").read_text(encoding="utf-8")
PAGE = (ROOT / "docs" / "part-3-breaks.md").read_text(encoding="utf-8")


def rows(text, first):
    """Each table row whose first cell matches, as a list of cells."""
    return [[c.strip() for c in re.split(r"(?<!\\)\|", line)[1:-1]] for line in text.splitlines() if re.match(first, line)]


def test_our_replay_gives_the_count_each_agent_reported_for_every_break():
    reported = [r for r in rows(REPORTS, r"\| ") if not r[0].startswith(("Rule (", "SPEC.md"))]
    ours = rows(PAGE, r"\| \d+ \| .+ \| .+ \| \d+ of ")
    assert len(reported) == len(ours) == 52
    for theirs, mine in zip(reported, ours):
        assert re.search(r"(\d+)(?: of |/)\d+", theirs[2]).group(1) == mine[3].split()[0], theirs
        assert ("missed" in mine[3]) == ("No" in theirs[2]), theirs
        after = re.search(r"(\d+)(?:/\d+| passed)", theirs[3])
        assert bool(after) == bool(mine[5]) and (not after or after.group(1) == mine[4].split()[0]), theirs


def test_the_17_to_19_minutes_can_be_worked_out_from_the_record():
    run = json.loads((ROOT / "results" / "part3-runs.json").read_text(encoding="utf-8"))
    agents, one = run["agents"].values(), run["one_agent_for_all_3_jobs"]
    work = sum(a["seconds_of_work"] for a in agents)
    installs, readings = (sorted(a[k] for a in agents) for k in ("seconds_of_install", "seconds_of_reading_before_the_plan"))
    assert work == 1187
    assert one["seconds"] == [work - sum(installs[1:]) - sum(readings[1:]), work - sum(installs[:2])]
